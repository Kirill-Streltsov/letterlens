"""Tenant isolation tests. They run as role letterlens_app with RLS active.

Each test states one isolation rule from docs/security/threat-model.md.
"""

from __future__ import annotations

import psycopg
import pytest

from letterlens.crypto import Kek, new_dek
from letterlens.db import Database, DbContext
from letterlens.db import repo as R
from letterlens.pipeline.state import PipelineState
from letterlens.synthetic import generate_corpus, to_document

pytestmark = pytest.mark.db
KEYS = R.KeyRing(Kek(new_dek()))


@pytest.fixture(scope="module")
def world(db: Database) -> dict[str, str]:
    """Two clients and an employee of an employer; one letter per client."""
    keys = KEYS
    ids: dict[str, str] = {}
    with db.session(DbContext.as_system()) as conn:
        for name in ("alice", "bob", "erin"):
            ids[name] = str(R.resolve_user(conn, f"rls:{name}")["id"])
        ids["t_emp"] = R.create_tenant(conn, "Employer")
        R.add_member(conn, ids["t_emp"], ids["erin"], "employee")
        doc = to_document(generate_corpus(1)[0])
        for owner in ("alice", "bob"):
            state = PipelineState(letter_id=R.new_id(), owner_id=ids[owner], document=doc)
            R.insert_letter(conn, keys, state, 30)
            ids[f"letter_{owner}"] = state.letter_id
    return ids


def ctx(world: dict[str, str], who: str) -> DbContext:
    return DbContext(user_id=world[who])


def visible_letters(db: Database, context: DbContext) -> set[str]:
    with db.session(context) as conn:
        return {r["id"] for r in conn.execute("SELECT id::text FROM letters").fetchall()}


def test_app_role_cannot_bypass_rls(db: Database) -> None:
    with db.session(DbContext()) as conn:
        row = conn.execute(
            "SELECT rolbypassrls, rolsuper FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
    assert row == {"rolbypassrls": False, "rolsuper": False}


def test_no_context_sees_nothing(db: Database, world: dict[str, str]) -> None:
    assert visible_letters(db, DbContext()) == set()


def test_client_sees_only_own_letters(db: Database, world: dict[str, str]) -> None:
    assert visible_letters(db, ctx(world, "alice")) == {world["letter_alice"]}
    assert visible_letters(db, ctx(world, "bob")) == {world["letter_bob"]}


def test_client_cannot_update_or_delete_foreign_letter(db: Database, world: dict[str, str]) -> None:
    with db.session(ctx(world, "bob")) as conn:
        assert R.delete_letter(conn, world["letter_alice"]) is None
        updated = conn.execute(
            "UPDATE letters SET status = 'failed' WHERE id = %s RETURNING id", (world["letter_alice"],)
        ).fetchone()
        assert updated is None


def test_client_cannot_insert_letter_for_someone_else(db: Database, world: dict[str, str]) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db.session(ctx(world, "bob")) as conn:
        conn.execute(
            "INSERT INTO letters (owner_id, status, language, state, expires_at)"
            " VALUES (%s, 'received', 'en', '\\x00', now())",
            (world["alice"],),
        )


def test_employee_membership_grants_no_letter_access(db: Database, world: dict[str, str]) -> None:
    assert visible_letters(db, ctx(world, "erin")) == set()


def test_employee_sees_own_tenant_but_not_other_members(db: Database, world: dict[str, str]) -> None:
    with db.session(ctx(world, "erin")) as conn:
        assert [r["id"] for r in conn.execute("SELECT id::text FROM tenants").fetchall()] == [world["t_emp"]]
        assert conn.execute("SELECT count(*) AS n FROM memberships").fetchone() == {"n": 1}
    with db.session(ctx(world, "bob")) as conn:
        assert conn.execute("SELECT count(*) AS n FROM tenants").fetchone() == {"n": 0}


def test_keys_of_other_users_are_hidden(db: Database, world: dict[str, str]) -> None:
    with db.session(ctx(world, "bob")) as conn:
        rows = conn.execute("SELECT user_id::text FROM user_keys").fetchall()
    assert {r["user_id"] for r in rows} <= {world["bob"]}


def test_audit_log_is_append_only(db: Database, world: dict[str, str]) -> None:
    with db.session(ctx(world, "alice")) as conn:
        R.audit(conn, world["alice"], "test.event", "letter", world["letter_alice"])
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db.session(ctx(world, "alice")) as conn:
        conn.execute("DELETE FROM audit_log")
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db.session(DbContext.as_system()) as conn:
        conn.execute("UPDATE audit_log SET action = 'x'")


def test_ledger_rows_of_others_are_hidden(db: Database, world: dict[str, str]) -> None:
    with db.session(DbContext.as_system()) as conn:
        conn.execute(
            "INSERT INTO llm_calls (task, provider, model, prompt_version, input_tokens,"
            " output_tokens, list_price_usd, latency_ms, attempts, fallback_used, ok, user_id)"
            " VALUES ('extract','p','m','v',1,1,0,1,1,false,true,%s)",
            (world["alice"],),
        )
    with db.session(ctx(world, "bob")) as conn:
        assert conn.execute(
            "SELECT count(*) AS n FROM llm_calls WHERE user_id = %s", (world["alice"],)
        ).fetchone() == {"n": 0}


def test_admin_cli_creates_tenant_and_invite(
    database_urls: tuple[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from letterlens import admin
    from letterlens.config import get_settings

    monkeypatch.setenv("LETTERLENS_DATABASE_URL", database_urls[1])
    monkeypatch.delenv("LETTERLENS_SSM_PREFIX", raising=False)
    get_settings.cache_clear()
    try:
        assert admin.main(["create-tenant", "CLI Employer", "--seats", "3"]) == 0
        tenant_id = capsys.readouterr().out.strip()
        assert admin.main(["invite", tenant_id]) == 0
        assert len(capsys.readouterr().out.strip()) == 14
    finally:
        get_settings.cache_clear()


def test_retention_job_purges_old_ledger_rows_only_in_system_context(
    db: Database, world: dict[str, str]
) -> None:
    with db.session(DbContext.as_system()) as conn:
        conn.execute(
            "INSERT INTO llm_calls (created_at, task, provider, model, prompt_version, input_tokens,"
            " output_tokens, list_price_usd, latency_ms, attempts, fallback_used, ok)"
            " VALUES (now() - interval '14 months','extract','p','m','old',1,1,0,1,1,false,true)"
        )
    with db.session(ctx(world, "alice")) as conn:
        conn.execute("DELETE FROM llm_calls")  # allowed statement, but RLS matches no rows
    with db.session(DbContext.as_system()) as conn:
        assert conn.execute(
            "SELECT count(*) AS n FROM llm_calls WHERE prompt_version = 'old'"
        ).fetchone() == {"n": 1}
        R.purge_expired(conn)
        assert conn.execute(
            "SELECT count(*) AS n FROM llm_calls WHERE prompt_version = 'old'"
        ).fetchone() == {"n": 0}
