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


