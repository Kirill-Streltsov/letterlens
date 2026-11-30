"""API integration tests: HTTP -> services -> PostgreSQL (RLS on) -> offline pipeline."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from tests.test_appstore import NOW, TX, Chain

from letterlens.api.app import create_app
from letterlens.billing import appstore
from letterlens.config import Settings
from letterlens.db import DbContext
from letterlens.db import repo as R
from letterlens.domain import LetterStatus
from letterlens.synthetic import generate_corpus, to_document

pytestmark = pytest.mark.db
WEBHOOK_SECRET = "whsec_test_secret"


@pytest.fixture
def client(database_urls: tuple[str, str]) -> Iterator[TestClient]:
    settings = Settings(
        env="test",
        database_url=database_urls[1],
        llm_provider="fake",
        stripe_webhook_secret=WEBHOOK_SECRET,
        free_letters_per_month=3,
    )
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client
    app.state.services.container.db.close()


def user() -> dict[str, str]:
    return {"X-Dev-User": f"u-{uuid.uuid4().hex[:8]}"}


def letter_body(n: int = 0, language: str = "en") -> dict[str, object]:
    doc = to_document(generate_corpus(1)[n]).model_dump(mode="json")
    return {"document": doc, "language": language}


def create(client: TestClient, headers: dict[str, str], n: int = 0) -> str:
    r = client.post("/v1/letters", json=letter_body(n), headers=headers)
    assert r.status_code == 202, r.text
    return str(r.json()["id"])


def test_requires_auth(client: TestClient) -> None:
    r = client.get("/v1/me")
    assert r.status_code == 401 and r.json()["code"] == "unauthorized"


def test_letter_lifecycle(client: TestClient) -> None:
    h = user()
    lid = create(client, h)
    view = client.get(f"/v1/letters/{lid}", headers=h).json()
    assert view["status"] == "ready"
    assert view["classification"]["letter_type"] == "tax"
    assert {d["status"] for d in view["facts"]["deadlines"]} == {"verified", "needs_check"}
    assert view["explanation"]["citations"]
    assert client.get("/v1/letters", headers=h).json()[0]["id"] == lid
    assert client.delete(f"/v1/letters/{lid}", headers=h).status_code == 204
    assert client.get(f"/v1/letters/{lid}", headers=h).status_code == 404


def test_other_users_get_404(client: TestClient) -> None:
    lid = create(client, user())
    intruder = user()
    assert client.get(f"/v1/letters/{lid}", headers=intruder).status_code == 404
    assert client.delete(f"/v1/letters/{lid}", headers=intruder).status_code == 404
    q = {"question": "What is this?", "language": "en"}
    assert client.post(f"/v1/letters/{lid}/questions", json=q, headers=intruder).status_code == 404


def test_idempotency_key(client: TestClient) -> None:
    h = {**user(), "Idempotency-Key": "abc-1"}
    a = client.post("/v1/letters", json=letter_body(), headers=h).json()
    b = client.post("/v1/letters", json=letter_body(), headers=h).json()
    assert a["id"] == b["id"]
    me = client.get("/v1/me", headers=h).json()
    assert me["letters_this_month"] == 1


def test_free_quota(client: TestClient) -> None:
    h = user()
    for _ in range(3):
        create(client, h)
    r = client.post("/v1/letters", json=letter_body(), headers=h)
    assert r.status_code == 402 and r.json()["code"] == "quota_exceeded"


def test_unknown_language_is_rejected(client: TestClient) -> None:
    r = client.post("/v1/letters", json=letter_body(language="xx"), headers=user())
    assert r.status_code == 400 and r.json()["code"] == "language_unavailable"


def test_validation_error_does_not_echo_input(client: TestClient) -> None:
    body = letter_body()
    body["document"]["lines"][0]["page"] = "SECRET-TEXT"  # type: ignore[index]
    r = client.post("/v1/letters", json=body, headers=user())
    assert r.status_code == 422 and "SECRET-TEXT" not in r.text


def test_question_guardrail(client: TestClient) -> None:
    h = user()
    lid = create(client, h)
    advice = client.post(
        f"/v1/letters/{lid}/questions",
        json={"question": "Sollte ich Einspruch einlegen?", "language": "de"},
        headers=h,
    ).json()
    assert advice["refused"] and advice["reason"] == "legal_advice"
    assert "Beratung" in advice["answer"]
    info = client.post(
        f"/v1/letters/{lid}/questions",
        json={"question": "What does Einspruch mean?", "language": "en"},
        headers=h,
    ).json()
    assert not info["refused"] and info["citations"]


def test_second_language(client: TestClient) -> None:
    h = user()
    lid = create(client, h)
    r = client.post(f"/v1/letters/{lid}/explanations", json={"language": "de"}, headers=h)
    assert r.status_code == 202 and r.json() == {"started": True}
    view = client.get(f"/v1/letters/{lid}?lang=de", headers=h).json()
    assert view["explanation"]["language"] == "de"
    assert set(view["explanation_languages"]) == {"en", "de"}


def test_employer_invite_grants_plus(client: TestClient) -> None:
    services = _services(client)
    with services.container.db.session(DbContext.as_system()) as conn:
        tenant = R.create_tenant(conn, f"Employer {uuid.uuid4().hex[:4]}", seats=5)
        code = "ABCD-EFGH-" + uuid.uuid4().hex[:4].upper()
        R.create_invite(conn, tenant, "employee", None, code)
    h = user()
    assert client.get("/v1/me", headers=h).json()["plan"] == "free"
    assert client.post("/v1/invites/redeem", json={"code": code}, headers=h).status_code == 204
    me = client.get("/v1/me", headers=h).json()
    assert me["plan"] == "plus" and me["memberships"][0]["tenant_id"] == tenant
    assert client.post("/v1/invites/redeem", json={"code": code}, headers=user()).status_code == 404


def test_account_deletion_crypto_shreds(client: TestClient) -> None:
    h = user()
    lid = create(client, h)
    assert client.get("/v1/me/export", headers=h).json()["letters"][0]["id"] == lid
    assert client.delete("/v1/me", headers=h).status_code == 204
    services = client.app.state.services  # type: ignore[attr-defined]
    with services.container.db.session(DbContext.as_system()) as conn:
        assert R.letter_row(conn, lid) is None
    # The sign-in account (email, password hash) is removed too.
    assert services.container.directory.deleted == [f"dev:{h['X-Dev-User']}"]


def test_cost_endpoint(client: TestClient) -> None:
    h = user()
    lid = create(client, h)
    cost = client.get(f"/v1/admin/letters/{lid}/cost", headers=h).json()
    assert cost["calls"] >= 2 and cost["input_tokens"] > 0
    assert client.get("/v1/admin/costs", headers=h).status_code == 403
    admin = {**user(), "X-Dev-Groups": "platform_admin"}
    assert client.get("/v1/admin/costs", headers=admin).status_code == 200


def stripe_signature(payload: bytes, secret: str) -> str:
    ts = int(time.time())
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def test_stripe_webhook_upgrades_plan_once(client: TestClient) -> None:
    h = user()
    me = client.get("/v1/me", headers=h).json()
    event = {
        "id": f"evt_{uuid.uuid4().hex}",
        "object": "event",
        "type": "customer.subscription.updated",
        "data": {
            "object": {
                "id": "sub_1",
                "object": "subscription",
                "status": "active",
                "customer": "cus_1",
                "current_period_end": int(time.time()) + 86400 * 30,
                "metadata": {"kind": "plus", "user_id": me["id"]},
                "items": {"data": [{"quantity": 1}]},
            }
        },
    }
    payload = json.dumps(event).encode()
    bad = client.post(
        "/v1/billing/stripe/webhook", content=payload, headers={"Stripe-Signature": "t=1,v1=00"}
    )
    assert bad.status_code == 400
    for _ in range(2):  # the second delivery is ignored
        r = client.post(
            "/v1/billing/stripe/webhook",
            content=payload,
            headers={"Stripe-Signature": stripe_signature(payload, WEBHOOK_SECRET)},
        )
        assert r.status_code == 204
    client.app.state.services.principals.invalidate("dev:" + h["X-Dev-User"])  # type: ignore[attr-defined]
    assert client.get("/v1/me", headers=h).json()["plan"] == "plus"


def test_security_headers(client: TestClient) -> None:
    r = client.get("/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Cache-Control"] == "no-store"
    assert r.headers["X-Request-Id"]


def test_origin_guard(database_urls: tuple[str, str]) -> None:
    settings = Settings(env="test", database_url=database_urls[1], origin_verify_secret="s3cret")
    with TestClient(create_app(settings)) as c:
        assert c.get("/health").status_code == 403
        assert c.get("/health", headers={"X-Origin-Verify": "wrong"}).status_code == 403
        assert c.get("/health", headers={"X-Origin-Verify": "s3cret"}).status_code == 200


# --- languages, retention, images, profile, App Store -------------------------------------------


def _services(client: TestClient):  # type: ignore[no-untyped-def]
    return client.app.state.services  # type: ignore[attr-defined]


def _make_plus(client: TestClient, headers: dict[str, str]) -> None:
    services = _services(client)
    sub = "dev:" + headers["X-Dev-User"]
    with services.container.db.session(DbContext.as_system()) as conn:
        R.update_user(
            conn,
            str(R.resolve_user(conn, sub)["id"]),
            plan="plus",
            plan_source="stripe",
            plan_expires_at=None,
        )
    services.principals.invalidate(sub)


def test_view_falls_back_to_the_letter_language_then_any(client: TestClient) -> None:
    h = user()
    r = client.post("/v1/letters", json=letter_body(language="ru"), headers=h)
    lid = r.json()["id"]
    view = client.get(f"/v1/letters/{lid}?lang=tr", headers=h).json()
    assert view["language"] == "ru"
    assert view["explanation"]["language"] == "ru"  # tr does not exist: the letter's own language
    assert set(view["explanation_languages"]) == {"en", "ru"}
    assert client.get(f"/v1/letters/{lid}?lang=en", headers=h).json()["explanation"]["language"] == "en"


def test_explanation_request_rules(client: TestClient) -> None:
    h = user()
    lid = create(client, h)
    url = f"/v1/letters/{lid}/explanations"
    assert client.post(url, json={"language": "xx"}, headers=h).status_code == 400
    assert client.post(url, json={"language": "en"}, headers=h).json() == {"started": False}
    assert client.post(url, json={"language": "tr"}, headers=user()).status_code == 404
    with _services(client).container.db.session(DbContext.as_system()) as conn:
        R.set_letter_status(conn, lid, LetterStatus.PROCESSING, None)
    busy = client.post(url, json={"language": "tr"}, headers=h)
    assert busy.status_code == 409 and busy.json()["code"] == "not_ready"


def test_retention_needs_plus_beyond_30_days(client: TestClient) -> None:
    h = user()
    lid = create(client, h)
    url = f"/v1/letters/{lid}"
    assert client.patch(url, json={"retention_days": 30}, headers=h).status_code == 204
    r = client.patch(url, json={"retention_days": 90}, headers=h)
    assert r.status_code == 402 and r.json()["code"] == "plus_required"
    assert client.patch(url, json={"retention_days": 366}, headers=h).status_code == 422
    assert client.patch(url, json={"retention_days": 30}, headers=user()).status_code == 404
    _make_plus(client, h)
    assert client.patch(url, json={"retention_days": 365}, headers=h).status_code == 204


class _FakeStorage:
    enabled = True

    def __init__(self) -> None:
        self.deleted: list[str] = []

    def upload_targets(self, owner_id: str, letter_id: str, count: int) -> list[dict[str, object]]:
        return [
            {"key": f"letters/{owner_id}/{letter_id}/{n}.jpg", "url": "https://s3", "fields": {}}
            for n in range(1, count + 1)
        ]

    def download_url(self, key: str) -> str:
        return f"https://s3/{key}"

    def delete(self, keys: list[str]) -> None:
        self.deleted.extend(keys)


def test_images_need_consent_and_are_deleted_with_the_letter(client: TestClient) -> None:
    h = user()
    lid = create(client, h)
    url = f"/v1/letters/{lid}/images"
    assert client.post(url, json={"count": 1, "consent": True}, headers=h).status_code == 501  # off
    container = _services(client).container
    storage = _FakeStorage()
    container.storage = storage
    assert client.post(url, json={"count": 2}, headers=h).status_code == 422  # no consent
    assert client.post(url, json={"count": 7, "consent": True}, headers=h).status_code == 422
    assert client.post(url, json={"count": 1, "consent": True}, headers=user()).status_code == 404
    r = client.post(url, json={"count": 2, "consent": True}, headers=h)
    keys = [t["key"] for t in r.json()["targets"]]
    assert len(keys) == 2 and all(f"/{lid}/" in k for k in keys)
    view = client.get(f"/v1/letters/{lid}", headers=h).json()
    assert view["image_urls"] == [f"https://s3/{k}" for k in keys]
    assert client.get("/v1/letters", headers=h).status_code == 200  # the list never signs image URLs
    assert client.delete(f"/v1/letters/{lid}", headers=h).status_code == 204
    assert storage.deleted == keys


def test_preferred_language(client: TestClient) -> None:
    h = user()
    assert client.patch("/v1/me", json={"preferred_language": "xx"}, headers=h).status_code == 400
    assert client.patch("/v1/me", json={"preferred_language": "uk"}, headers=h).status_code == 204
    assert client.get("/v1/me", headers=h).json()["preferred_language"] == "uk"


def test_appstore_purchase_belongs_to_the_buyer(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:

    chain = Chain()
    real = appstore.verify_signed_payload
    monkeypatch.setattr(
        "letterlens.billing.service.verify_signed_payload",
        lambda token: real(token, root_der=chain.root_der(), now=NOW),
    )
    h = user()
    me = client.get("/v1/me", headers=h).json()
    url = "/v1/billing/appstore/transactions"
    foreign = chain.sign({**TX, "appAccountToken": str(uuid.uuid4())})
    assert client.post(url, json={"signed_transaction": foreign}, headers=h).status_code == 403
    assert client.get("/v1/me", headers=h).json()["plan"] == "free"
    own = chain.sign({**TX, "appAccountToken": me["id"]})
    r = client.post(url, json={"signed_transaction": own}, headers=h)
    assert r.status_code == 200 and r.json()["plan"] == "plus"
    assert client.get("/v1/me", headers=h).json()["plan"] == "plus"
    other_root = Chain().sign({**TX, "appAccountToken": me["id"]})
    assert client.post(url, json={"signed_transaction": other_root}, headers=h).status_code == 400


def test_appstore_notification_applies_once(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:

    chain = Chain()
    real = appstore.verify_signed_payload
    monkeypatch.setattr(
        "letterlens.billing.service.verify_signed_payload",
        lambda token: real(token, root_der=chain.root_der(), now=NOW),
    )
    h = user()
    me = client.get("/v1/me", headers=h).json()
    services = _services(client)
    expired = {**TX, "appAccountToken": me["id"], "expiresDate": int(NOW.timestamp() * 1000) - 1000}
    note = {
        "notificationType": "EXPIRED",
        "notificationUUID": str(uuid.uuid4()),
        "data": {"signedTransactionInfo": chain.sign(expired)},
    }
    _make_plus(client, h)
    url = "/v1/billing/appstore/notifications"
    assert client.post(url, json={"signedPayload": chain.sign(note)}).status_code == 204
    services.principals.invalidate("dev:" + h["X-Dev-User"])
    assert client.get("/v1/me", headers=h).json()["plan"] == "free"
    _make_plus(client, h)  # the same notification again changes nothing
    assert client.post(url, json={"signedPayload": chain.sign(note)}).status_code == 204
    services.principals.invalidate("dev:" + h["X-Dev-User"])
    assert client.get("/v1/me", headers=h).json()["plan"] == "plus"
    assert client.post(url, json={"signedPayload": Chain().sign(note)}).status_code == 400


def test_checkout_rules(client: TestClient) -> None:
    h = user()
    r = client.post("/v1/billing/checkout", json={"product": "plus"}, headers=h)
    assert r.status_code == 501 and r.json()["code"] == "billing_disabled"
    r = client.post(
        "/v1/billing/checkout",
        json={"product": "seats", "tenant_id": str(uuid.uuid4()), "quantity": 3},
        headers=h,
    )
    assert r.status_code == 403  # only the service's admins buy seats


def test_stripe_subscription_end_downgrades_and_seats_follow_quantity(client: TestClient) -> None:
    h = user()
    me = client.get("/v1/me", headers=h).json()
    services = _services(client)
    with services.container.db.session(DbContext.as_system()) as conn:
        tenant = R.create_tenant(conn, f"S {uuid.uuid4().hex[:4]}")

    def send(event_type: str, obj: dict[str, object]) -> None:
        payload = json.dumps(
            {"id": f"evt_{uuid.uuid4().hex}", "object": "event", "type": event_type, "data": {"object": obj}}
        ).encode()
        ts = int(time.time())
        sig = hmac.new(WEBHOOK_SECRET.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
        r = client.post(
            "/v1/billing/stripe/webhook", content=payload, headers={"Stripe-Signature": f"t={ts},v1={sig}"}
        )
        assert r.status_code == 204, r.text

    _make_plus(client, h)
    send(
        "customer.subscription.deleted",
        {"status": "canceled", "customer": "cus_1", "metadata": {"kind": "plus", "user_id": me["id"]}},
    )
    services.principals.invalidate("dev:" + h["X-Dev-User"])
    assert client.get("/v1/me", headers=h).json()["plan"] == "free"
    seats = {"kind": "seats", "tenant_id": tenant}
    send(
        "customer.subscription.updated",
        {"status": "active", "customer": "cus_2", "metadata": seats, "items": {"data": [{"quantity": 4}]}},
    )
    with services.container.db.session(DbContext.as_system()) as conn:
        assert conn.execute("SELECT seats FROM tenants WHERE id = %s", (tenant,)).fetchone()["seats"] == 4
    send("customer.subscription.deleted", {"status": "canceled", "customer": "cus_2", "metadata": seats})
    with services.container.db.session(DbContext.as_system()) as conn:
        assert conn.execute("SELECT seats FROM tenants WHERE id = %s", (tenant,)).fetchone()["seats"] == 0


def test_profile_change_shows_at_once_on_every_instance(database_urls: tuple[str, str]) -> None:
    """Two API instances (two Lambdas): a language saved on one is returned by the other at once.

    The app switches its own language from GET /v1/me right after PATCH /v1/me; a stale cached
    profile on the other instance kept the old language.
    """
    apps = [
        create_app(Settings(env="test", database_url=database_urls[1], llm_provider="fake")) for _ in range(2)
    ]
    try:
        with TestClient(apps[0]) as first, TestClient(apps[1]) as second:
            h = user()
            assert second.get("/v1/me", headers=h).json()["preferred_language"] == "en"  # now cached
            assert first.patch("/v1/me", json={"preferred_language": "de"}, headers=h).status_code == 204
            assert second.get("/v1/me", headers=h).json()["preferred_language"] == "de"
    finally:
        for app in apps:
            app.state.services.container.db.close()
