"""Pre-sign-up guard: throwaway mailboxes and the pool-wide hourly limit on new accounts."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from letterlens import handlers
from letterlens.db import Database, DbContext
from letterlens.observability import METRICS
from letterlens.signup import (
    DISPOSABLE_EMAIL,
    SIGNUP_KEY,
    SIGNUP_LIMIT,
    SignUpRejectedError,
    check_sign_up,
    is_disposable,
)


@pytest.mark.parametrize(
    "email",
    [
        "a@mailinator.com",
        "A@MAILINATOR.COM",
        "x@sub.yopmail.com",
        "x@guerrillamail.de.",
        "y@10minutemail.com",
    ],
)
def test_throwaway_mailboxes_are_refused(email: str) -> None:
    assert is_disposable(email)
    with pytest.raises(SignUpRejectedError) as exc:
        check_sign_up(email, None, per_hour=20)
    assert exc.value.code == DISPOSABLE_EMAIL
    assert str(exc.value).startswith("disposable_email:")


@pytest.mark.parametrize(
    "email",
    [
        "olena@gmail.com",
        "a@web.de",
        "b@gmx.de",
        "c@t-online.de",
        "d@outlook.com",
        "e@mailinator.com.example.org",
    ],
)
def test_regular_mailboxes_pass(email: str) -> None:
    assert not is_disposable(email)
    check_sign_up(email, None, per_hour=20)


def test_metric_is_registered_within_the_free_tier() -> None:
    assert "SignUpRejected" in METRICS
    assert len(METRICS) <= 10  # CloudWatch free tier: 10 custom metrics


class _BrokenDb:
    def session(self, ctx: DbContext) -> Any:
        raise OSError("database unreachable")


def test_limit_fails_open_when_the_database_is_down() -> None:
    check_sign_up("olena@gmail.com", _BrokenDb(), per_hour=1)  # type: ignore[arg-type]


@pytest.mark.db
def test_hourly_limit_counts_all_sign_ups_together(database_urls: tuple[str, str]) -> None:
    db = Database(database_urls[1], max_size=1)
    try:
        with db.session(DbContext.as_system()) as conn:
            conn.execute("DELETE FROM rate_limits WHERE key = %s", (SIGNUP_KEY,))
        for n in range(3):
            check_sign_up(f"person{n}-{uuid.uuid4().hex[:6]}@gmail.com", db, per_hour=3)
        with pytest.raises(SignUpRejectedError) as exc:
            check_sign_up("late@gmail.com", db, per_hour=3)
        assert exc.value.code == SIGNUP_LIMIT
    finally:
        with db.session(DbContext.as_system()) as conn:
            conn.execute("DELETE FROM rate_limits WHERE key = %s", (SIGNUP_KEY,))
        db.close()


def _event(source: str, email: str) -> dict[str, Any]:
    return {"triggerSource": source, "request": {"userAttributes": {"email": email}}, "response": {}}


def test_trigger_returns_the_event_and_skips_operator_created_users(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handlers, "_signup_db", lambda: None)
    ok = _event("PreSignUp_SignUp", "olena@gmail.com")
    assert handlers.pre_sign_up(ok, None) is ok
    admin = _event("PreSignUp_AdminCreateUser", "ops@mailinator.com")
    assert handlers.pre_sign_up(admin, None) is admin
    with pytest.raises(SignUpRejectedError):
        handlers.pre_sign_up(_event("PreSignUp_SignUp", "x@mailinator.com"), None)
