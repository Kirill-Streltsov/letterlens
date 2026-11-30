"""Cognito pre-sign-up check: no throwaway mailboxes, and a limit on new accounts for the whole pool.

Every free account may use the language model a little each day, so many new accounts at once could
use up the model budget. Cognito calls this check before it creates an account (a "pre sign-up"
Lambda trigger, free). It cannot see IP addresses, so the hourly limit counts all sign-ups together:
during a flood, real people wait too, but the budget and the 50 confirmation emails a day that
Cognito's own email sender allows stay available.

A rejection reaches the client as Cognito's UserLambdaValidationException, whose message contains
the code in front of the colon ("disposable_email: ..."); the web and iOS apps map the code to a
message for people.
"""

from __future__ import annotations

import logging
from pathlib import Path

from letterlens.db import Database, DbContext
from letterlens.db.repo import hit_rate_limit

log = logging.getLogger("letterlens.signup")

DISPOSABLE_EMAIL = "disposable_email"
SIGNUP_LIMIT = "signup_limit"

_DOMAINS_FILE = Path(__file__).with_name("disposable_domains.txt")
SIGNUP_KEY = "signup:all"
WINDOW_SECONDS = 3600


class SignUpRejectedError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _load_domains() -> frozenset[str]:
    lines = _DOMAINS_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(s.strip().lower() for s in lines if s.strip() and not s.startswith("#"))


DISPOSABLE_DOMAINS = _load_domains()


def is_disposable(email: str) -> bool:
    """True for an address at a known throwaway-mailbox service or one of its subdomains."""
    domain = email.rsplit("@", 1)[-1].strip().lower().rstrip(".")
    labels = domain.split(".")
    return any(".".join(labels[i:]) in DISPOSABLE_DOMAINS for i in range(len(labels) - 1))


def check_sign_up(email: str, db: Database | None, per_hour: int) -> None:
    """Raise SignUpRejectedError when the account must not be created.

    The hourly limit fails open: if the database cannot be reached in time, the sign-up goes on,
    because Cognito gives the trigger only 5 seconds and a real person is waiting.
    """
    if is_disposable(email):
        raise SignUpRejectedError(DISPOSABLE_EMAIL, "use a permanent email address")
    if db is None:
        return
    try:
        with db.session(DbContext.as_system()) as conn:
            over = hit_rate_limit(conn, SIGNUP_KEY, per_hour, WINDOW_SECONDS)
    except Exception:
        log.warning("sign-up limit not checked: database unavailable", exc_info=True)
        return
    if over:
        log.warning("sign-up limit reached", extra={"per_hour": per_hour})
        raise SignUpRejectedError(SIGNUP_LIMIT, "too many new accounts right now, try again later")
