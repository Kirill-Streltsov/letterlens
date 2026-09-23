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

    picks = [generate_corpus(1, seed=77)[i] for i in (0, 5, 13, 16)] + [HANDWRITTEN[0], HANDWRITTEN[11]]
    languages = ["en", "uk", "tr", "ar", "en", "de"]
    with TestClient(app) as client:
        ids = []
        for letter, lang in zip(picks, languages, strict=True):
            body = {"document": to_document(letter).model_dump(mode="json"), "language": lang}
            r = client.post("/v1/letters", json=body, headers=CLIENT)
            r.raise_for_status()
            ids.append(r.json()["id"])
    print(f"seeded {len(ids)} letters for demo-client")


if __name__ == "__main__":
    main()
