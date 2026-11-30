"""SQL repositories. Every function takes a connection from Database.session().

RLS decides which rows a function can see. Functions do not filter by owner
for security; they filter by owner only where the query needs it.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from psycopg.types.json import Jsonb

from letterlens.crypto import DekCache, Kek, decrypt, encrypt, new_dek
from letterlens.db import Conn, Database, DbContext
from letterlens.domain import LetterStatus
from letterlens.llm.types import LLMCall
from letterlens.pipeline.state import PipelineState


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Users and memberships
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Membership:
    tenant_id: str
    role: str
    name: str


def resolve_user(conn: Conn, cognito_sub: str) -> dict[str, Any]:
    """Find or create the user for a token subject. Needs the system context."""
    conn.execute(
        "INSERT INTO users (cognito_sub) VALUES (%s) ON CONFLICT (cognito_sub) DO NOTHING",
        (cognito_sub,),
    )
    row = conn.execute("SELECT * FROM users WHERE cognito_sub = %s", (cognito_sub,)).fetchone()
    assert row is not None
    return row


def memberships(conn: Conn, user_id: str) -> list[Membership]:
    rows = conn.execute(
        "SELECT m.tenant_id::text, m.role, t.name FROM memberships m"
        " JOIN tenants t ON t.id = m.tenant_id WHERE m.user_id = %s",
        (user_id,),
    ).fetchall()
    return [Membership(r["tenant_id"], r["role"], r["name"]) for r in rows]


def get_user(conn: Conn, user_id: str) -> dict[str, Any] | None:
    return conn.execute("SELECT * FROM users WHERE id = %s", (user_id,)).fetchone()


def update_user(conn: Conn, user_id: str, **fields: Any) -> None:
    allowed = {
        "display_name",
        "preferred_language",
        "plan",
        "plan_source",
        "plan_expires_at",
        "stripe_customer_id",
    }
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    assignments = ", ".join(f"{k} = %({k})s" for k in sets)
    conn.execute(f"UPDATE users SET {assignments} WHERE id = %(id)s", {**sets, "id": user_id})


def delete_user(conn: Conn, user_id: str) -> list[str]:
    """Delete the user and everything they own. Returns S3 keys to delete."""
    rows = conn.execute("SELECT image_keys FROM letters WHERE owner_id = %s", (user_id,)).fetchall()
    keys = [k for r in rows for k in r["image_keys"]]
    conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
    return keys


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------


class KeyRing:
    """Unwraps per-user DEKs with the KEK and caches them briefly."""

    def __init__(self, kek: Kek, cache: DekCache | None = None) -> None:
        self.kek = kek
        self.cache = cache or DekCache()

    def dek_for(self, conn: Conn, user_id: str, create: bool = False) -> bytes:
        cached = self.cache.get(user_id)
        if cached is not None:
            return cached
        row = conn.execute("SELECT wrapped_dek FROM user_keys WHERE user_id = %s", (user_id,)).fetchone()
        if row is None:
            if not create:
                raise LookupError("no data key for this user")
            dek = new_dek()
            conn.execute(
                "INSERT INTO user_keys (user_id, wrapped_dek, kek_version) VALUES (%s, %s, %s)"
                " ON CONFLICT (user_id) DO NOTHING",
                (user_id, self.kek.wrap(dek, user_id), self.kek.version),
            )
            # Another request may have created the key first; read the stored one.
            stored = conn.execute(
                "SELECT wrapped_dek FROM user_keys WHERE user_id = %s", (user_id,)
            ).fetchone()
            assert stored is not None
            dek = self.kek.unwrap(bytes(stored["wrapped_dek"]), user_id)
        else:
            dek = self.kek.unwrap(bytes(row["wrapped_dek"]), user_id)
        self.cache.put(user_id, dek)
        return dek

    def seal(self, conn: Conn, owner_id: str, record_id: str, plaintext: bytes) -> bytes:
        return encrypt(self.dek_for(conn, owner_id, create=True), plaintext, record_id)

    def open(self, conn: Conn, owner_id: str, record_id: str, blob: bytes) -> bytes:
        return decrypt(self.dek_for(conn, owner_id), bytes(blob), record_id)


# ---------------------------------------------------------------------------
# Letters
# ---------------------------------------------------------------------------


def insert_letter(conn: Conn, keys: KeyRing, state: PipelineState, retention_days: int) -> datetime:
    expires = utcnow() + timedelta(days=retention_days)
    blob = keys.seal(conn, state.owner_id, state.letter_id, state.model_dump_json().encode())
    conn.execute(
        "INSERT INTO letters (id, owner_id, status, language, state, expires_at)"
        " VALUES (%s, %s, 'received', %s, %s, %s)",
        (state.letter_id, state.owner_id, state.language, blob, expires),
    )
    return expires


def letter_row(conn: Conn, letter_id: str) -> dict[str, Any] | None:
    return conn.execute(
        "SELECT id::text, owner_id::text, status, letter_type, language, state, image_keys,"
        " degraded, error, created_at, updated_at, expires_at FROM letters WHERE id = %s",
        (letter_id,),
    ).fetchone()


def load_state(conn: Conn, keys: KeyRing, row: dict[str, Any]) -> PipelineState:
    raw = keys.open(conn, row["owner_id"], row["id"], row["state"])
    return PipelineState.model_validate_json(raw)


def save_state(conn: Conn, keys: KeyRing, state: PipelineState) -> None:
    blob = keys.seal(conn, state.owner_id, state.letter_id, state.model_dump_json().encode())
    letter_type = state.classification.letter_type.value if state.classification else None
    conn.execute(
        "UPDATE letters SET state = %s, letter_type = coalesce(%s, letter_type), degraded = %s,"
        " updated_at = now() WHERE id = %s",
        (blob, letter_type, state.degraded, state.letter_id),
    )


def set_letter_status(conn: Conn, letter_id: str, status: LetterStatus, error: str | None) -> None:
    conn.execute(
        "UPDATE letters SET status = %s, error = %s, updated_at = now() WHERE id = %s",
        (status.value, error, letter_id),
    )


def list_letters(conn: Conn, owner_id: str, limit: int = 100) -> list[dict[str, Any]]:
    return conn.execute(
        "SELECT id::text, owner_id::text, status, letter_type, language, state, image_keys,"
        " degraded, error, created_at, updated_at, expires_at FROM letters"
        " WHERE owner_id = %s ORDER BY created_at DESC LIMIT %s",
        (owner_id, limit),
    ).fetchall()


def set_retention(conn: Conn, letter_id: str, days: int) -> datetime | None:
    row = conn.execute(
        "UPDATE letters SET expires_at = created_at + make_interval(days => %s)"
        " WHERE id = %s RETURNING expires_at",
        (days, letter_id),
    ).fetchone()
    return row["expires_at"] if row else None


def add_image_keys(conn: Conn, letter_id: str, keys: list[str]) -> None:
    conn.execute(
        "UPDATE letters SET image_keys = image_keys || %s::text[] WHERE id = %s",
        (keys, letter_id),
    )


def delete_letter(conn: Conn, letter_id: str) -> list[str] | None:
    row = conn.execute("DELETE FROM letters WHERE id = %s RETURNING image_keys", (letter_id,)).fetchone()
    return list(row["image_keys"]) if row else None


def purge_expired(conn: Conn, limit: int = 500) -> tuple[int, list[str]]:
    rows = conn.execute(
        "DELETE FROM letters WHERE id IN ("
        " SELECT id FROM letters WHERE expires_at < now() ORDER BY expires_at LIMIT %s)"
        " RETURNING image_keys",
        (limit,),
    ).fetchall()
    conn.execute("DELETE FROM rate_limits WHERE window_start < now() - interval '1 day'")
    conn.execute("DELETE FROM idempotency_keys WHERE created_at < now() - interval '2 days'")
    conn.execute("DELETE FROM llm_calls WHERE created_at < now() - interval '13 months'")
    return len(rows), [k for r in rows for k in r["image_keys"]]


# ---------------------------------------------------------------------------
# Tenants and invites
# ---------------------------------------------------------------------------


def hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def create_invite(conn: Conn, tenant_id: str, role: str, created_by: str | None, code: str) -> None:
    conn.execute(
        "INSERT INTO tenant_invites (code_hash, tenant_id, role, created_by, expires_at)"
        " VALUES (%s, %s, %s, %s, now() + interval '14 days')",
        (hash_code(code), tenant_id, role, created_by),
    )


def redeem_invite(conn: Conn, code: str, user_id: str) -> dict[str, Any] | None:
    """System context: the user is not yet a member of the tenant."""
    row = conn.execute(
        "UPDATE tenant_invites SET used_by = %s, used_at = now() WHERE code_hash = %s"
        " AND used_at IS NULL AND expires_at > now() RETURNING tenant_id::text, role",
        (user_id, hash_code(code)),
    ).fetchone()
    if row is None:
        return None
    conn.execute(
        "INSERT INTO memberships (tenant_id, user_id, role) VALUES (%s, %s, %s)"
        " ON CONFLICT (tenant_id, user_id) DO UPDATE SET role = EXCLUDED.role",
        (row["tenant_id"], user_id, row["role"]),
    )
    return row


def create_tenant(conn: Conn, name: str, seats: int = 0) -> str:
    row = conn.execute(
        "INSERT INTO tenants (name, seats) VALUES (%s, %s) RETURNING id::text", (name, seats)
    ).fetchone()
    assert row is not None
    return str(row["id"])


def add_member(conn: Conn, tenant_id: str, user_id: str, role: str) -> None:
    conn.execute(
        "INSERT INTO memberships (tenant_id, user_id, role) VALUES (%s, %s, %s)"
        " ON CONFLICT (tenant_id, user_id) DO UPDATE SET role = EXCLUDED.role",
        (tenant_id, user_id, role),
    )


def set_tenant_seats(conn: Conn, tenant_id: str, seats: int, stripe_customer: str | None) -> None:
    conn.execute(
        "UPDATE tenants SET seats = %s, stripe_customer_id = coalesce(%s, stripe_customer_id) WHERE id = %s",
        (seats, stripe_customer, tenant_id),
    )


# ---------------------------------------------------------------------------
# Quotas, rate limits, idempotency
# ---------------------------------------------------------------------------


def period(now: datetime | None = None) -> str:
    return (now or utcnow()).strftime("%Y-%m")


def letters_this_month(conn: Conn, user_id: str) -> int:
    row = conn.execute(
        "SELECT letters FROM usage_counters WHERE user_id = %s AND period = %s",
        (user_id, period()),
    ).fetchone()
    return int(row["letters"]) if row else 0


def consume_letter_quota(conn: Conn, user_id: str, limit: int | None) -> bool:
    """Atomically count one letter. Returns False when the monthly limit is reached."""
    row = conn.execute(
        "INSERT INTO usage_counters (user_id, period, letters) VALUES (%s, %s, 1)"
        " ON CONFLICT (user_id, period) DO UPDATE SET letters = usage_counters.letters + 1"
        " WHERE %s::int IS NULL OR usage_counters.letters < %s::int RETURNING letters",
        (user_id, period(), limit, limit),
    ).fetchone()
    return row is not None


def hit_rate_limit(conn: Conn, key: str, limit: int, window_seconds: int = 60) -> bool:
    """Fixed-window counter. Returns True when the request must be rejected."""
    row = conn.execute(
        "INSERT INTO rate_limits (key, window_start, count) VALUES"
        " (%s, to_timestamp(floor(extract(epoch FROM now()) / %s) * %s), 1)"
        " ON CONFLICT (key, window_start) DO UPDATE SET count = rate_limits.count + 1"
        " RETURNING count",
        (key, window_seconds, window_seconds),
    ).fetchone()
    assert row is not None
    return int(row["count"]) > limit


def idempotent_response(conn: Conn, user_id: str, key: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT response FROM idempotency_keys WHERE user_id = %s AND key = %s", (user_id, key)
    ).fetchone()
    return row["response"] if row else None


def store_idempotent_response(conn: Conn, user_id: str, key: str, response: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO idempotency_keys (user_id, key, response) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        (user_id, key, Jsonb(response)),
    )


# ---------------------------------------------------------------------------
# Audit and billing events
# ---------------------------------------------------------------------------


def audit(
    conn: Conn,
    actor_id: str | None,
    action: str,
    target_type: str,
    target_id: str,
    tenant_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        "INSERT INTO audit_log (actor_id, tenant_id, action, target_type, target_id, details)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (actor_id, tenant_id, action, target_type, target_id, Jsonb(details or {})),
    )


def first_time_event(conn: Conn, provider: str, event_id: str) -> bool:
    row = conn.execute(
        "INSERT INTO billing_events (provider, event_id) VALUES (%s, %s)"
        " ON CONFLICT DO NOTHING RETURNING event_id",
        (provider, event_id),
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# Cost ledger
# ---------------------------------------------------------------------------


class PgLedger:
    """UsageLedger backed by table llm_calls. Uses its own short system transactions."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def month_spend_usd(self) -> float:
        with self.db.session(DbContext.as_system()) as conn:
            row = conn.execute(
                "SELECT coalesce(sum(list_price_usd), 0)::float AS usd FROM llm_calls"
                " WHERE created_at >= date_trunc('month', now())"
            ).fetchone()
        return float(row["usd"]) if row else 0.0

    def day_spend_usd(self) -> float:
        with self.db.session(DbContext.as_system()) as conn:
            row = conn.execute(
                "SELECT coalesce(sum(list_price_usd), 0)::float AS usd FROM llm_calls"
                " WHERE created_at >= date_trunc('day', now())"
            ).fetchone()
        return float(row["usd"]) if row else 0.0

    def user_tokens_today(self, user_id: str) -> int:
        with self.db.session(DbContext.as_system()) as conn:
            row = conn.execute(
                "SELECT coalesce(sum(input_tokens + output_tokens), 0)::int AS t FROM llm_calls"
                " WHERE user_id = %s AND created_at >= date_trunc('day', now())",
                (user_id,),
            ).fetchone()
        return int(row["t"]) if row else 0

    def record(self, call: LLMCall) -> None:
        with self.db.session(DbContext.as_system()) as conn:
            conn.execute(
                "INSERT INTO llm_calls (task, provider, model, prompt_version, input_tokens,"
                " output_tokens, list_price_usd, latency_ms, attempts, fallback_used, ok, error,"
                " user_id, letter_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                " %s, %s)",
                (
                    call.task.value,
                    call.provider,
                    call.model,
                    call.prompt_version,
                    call.input_tokens,
                    call.output_tokens,
                    call.list_price_usd,
                    call.latency_ms,
                    call.attempts,
                    call.fallback_used,
                    call.ok,
                    call.error,
                    _uuid_or_none(call.user_id),
                    _uuid_or_none(call.letter_id),
                ),
            )


def _uuid_or_none(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


def cost_report(conn: Conn, days: int) -> list[dict[str, Any]]:
    return conn.execute(
        "SELECT date_trunc('day', created_at)::date AS day, task, model, prompt_version,"
        " count(*)::int AS calls, count(*) FILTER (WHERE NOT ok)::int AS failures,"
        " sum(input_tokens)::int AS input_tokens, sum(output_tokens)::int AS output_tokens,"
        " round(sum(list_price_usd), 6)::float AS list_price_usd,"
        " percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms)::int AS p50_ms,"
        " percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)::int AS p95_ms"
        " FROM llm_calls WHERE created_at >= now() - make_interval(days => %s)"
        " GROUP BY 1, 2, 3, 4 ORDER BY 1 DESC, 2",
        (days,),
    ).fetchall()


def letter_cost(conn: Conn, letter_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT count(*)::int AS calls, coalesce(sum(input_tokens), 0)::int AS input_tokens,"
        " coalesce(sum(output_tokens), 0)::int AS output_tokens,"
        " coalesce(round(sum(list_price_usd), 6), 0)::float AS list_price_usd"
        " FROM llm_calls WHERE letter_id = %s",
        (letter_id,),
    ).fetchone()
    assert row is not None
    return row


# ---------------------------------------------------------------------------
# Pipeline state store
# ---------------------------------------------------------------------------


class PgStateStore:
    """StateStore for the pipeline. Runs in the system context (trusted worker)."""

    def __init__(self, db: Database, keys: KeyRing) -> None:
        self.db = db
        self.keys = keys

    def load_state(self, letter_id: str) -> PipelineState:
        with self.db.session(DbContext.as_system()) as conn:
            row = letter_row(conn, letter_id)
            if row is None:
                raise LookupError(f"letter {letter_id} not found")
            return load_state(conn, self.keys, row)

    def save_state(self, state: PipelineState) -> None:
        with self.db.session(DbContext.as_system()) as conn:
            save_state(conn, self.keys, state)

    def set_status(self, letter_id: str, status: LetterStatus, error: str | None = None) -> None:
        with self.db.session(DbContext.as_system()) as conn:
            set_letter_status(conn, letter_id, status, error)
