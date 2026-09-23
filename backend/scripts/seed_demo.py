"""Seed a local database with demo letters.

Run after migrations: uv run python scripts/seed_demo.py
Sign in on the web app (local mode) as "demo-client".
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from evals.handwritten import HANDWRITTEN
from letterlens.api.app import create_app
from letterlens.config import Settings
from letterlens.db import DbContext
from letterlens.db import repo as R
from letterlens.synthetic import generate_corpus, to_document

CLIENT = {"X-Dev-User": "demo-client"}


def main() -> None:
    settings = Settings(free_letters_per_month=1000)
    app = create_app(settings)
    services = app.state.services
    with services.container.db.session(DbContext.as_system()) as conn:
        client_user = R.resolve_user(conn, "dev:demo-client")
        R.update_user(conn, str(client_user["id"]), display_name="Olena K.", preferred_language="uk")

