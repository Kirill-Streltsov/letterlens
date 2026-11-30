"""AWS Lambda entry points.

api:       Lambda Function URL -> FastAPI (through Mangum)
worker:    one Step Functions task state = one pipeline step
status:    Step Functions success/failure states update the letter status
retention: EventBridge Scheduler, daily: delete expired letters and images
pre_sign_up: Cognito trigger before an account is created (letterlens.signup)
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from letterlens.config import get_settings
from letterlens.container import Container
from letterlens.domain import LetterStatus
from letterlens.observability import configure_logging, emit_metric

log = logging.getLogger("letterlens.handlers")


@lru_cache(maxsize=1)
def _container() -> Container:
    from letterlens.secrets import load_ssm_into_env

    load_ssm_into_env()
    settings = get_settings()
    configure_logging(settings.log_level)
    return Container(settings)


@lru_cache(maxsize=1)
def _asgi() -> Any:
    from mangum import Mangum

    from letterlens.api.app import create_app

    return Mangum(create_app(container=_container()), lifespan="off")


def api(event: dict[str, Any], context: Any) -> dict[str, Any]:
    result: dict[str, Any] = _asgi()(event, context)
    return result


def worker(event: dict[str, Any], context: Any) -> dict[str, Any]:
    from letterlens.pipeline.runner import run_step

    c = _container()
    state = run_step(event["step"], event["letter_id"], c.state_store, c.deps, event.get("language"))
    if event["step"] == "verify" and state.facts is not None:
        emit_metric("GroundingRate", state.facts.grounding_rate)
    return {"letter_id": event["letter_id"], "degraded": state.degraded}


def status(event: dict[str, Any], context: Any) -> dict[str, Any]:
    c = _container()
    letter_id = event["letter_id"]
    if event.get("failed"):
        error = str(event.get("error", "PipelineError"))[:120]
        c.state_store.set_status(letter_id, LetterStatus.FAILED, error)
        emit_metric("PipelineFailed", 1)
    else:
        c.state_store.set_status(letter_id, LetterStatus.READY, None)
        emit_metric("PipelineSucceeded", 1)
        if event.get("degraded"):
            emit_metric("PipelineDegraded", 1)
    return {"letter_id": letter_id}


def retention(event: dict[str, Any], context: Any) -> dict[str, Any]:
    from letterlens.db import DbContext
    from letterlens.db.repo import audit, purge_expired

    c = _container()
    total = 0
    while True:
        with c.db.session(DbContext.as_system()) as conn:
            deleted, keys = purge_expired(conn)
            if deleted:
                audit(conn, None, "retention.purge", "letters", "batch", details={"count": deleted})
        c.storage.delete(keys)
        total += deleted
        if deleted < 500:
            break
    log.info("retention done", extra={"deleted": total})
    return {"deleted": total}


@lru_cache(maxsize=1)
def _signup_db() -> Any:
    """A small pool of its own: the trigger needs only the database, and Cognito waits 5 seconds."""
    from letterlens.db import Database
    from letterlens.secrets import load_ssm_into_env

    load_ssm_into_env()
    settings = get_settings()
    configure_logging(settings.log_level)
    return Database(settings.database_url.get_secret_value(), max_size=1, open_timeout=2.0)


def pre_sign_up(event: dict[str, Any], context: Any) -> dict[str, Any]:
    from letterlens.signup import SignUpRejectedError, check_sign_up, is_disposable

    # Accounts an operator creates (AdminCreateUser) are not limited.
    if event.get("triggerSource") != "PreSignUp_SignUp":
        return event
    email = str(event.get("request", {}).get("userAttributes", {}).get("email", ""))
    try:
        # A throwaway address is refused before SSM and the database are touched (Cognito waits 5 s).
        db = None if is_disposable(email) else _signup_db()
        check_sign_up(email, db, get_settings().signups_per_hour)
    except SignUpRejectedError as exc:
        emit_metric("SignUpRejected", 1, reason=exc.code)
        raise
    return event
