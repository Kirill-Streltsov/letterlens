"""Lambda entry points (worker, status, retention), the Step Functions runner and S3 image storage.

These run only in AWS, so these tests are the only check before a deploy.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from letterlens import handlers
from letterlens.domain import LetterStatus
from letterlens.pipeline.runner import EXPLAIN_ONLY, StepFunctionsRunner
from letterlens.pipeline.state import InMemoryStateStore
from letterlens.storage import MAX_IMAGE_BYTES, S3Storage

# -- handlers -------------------------------------------------------------------------------


class _Storage:
    def __init__(self) -> None:
        self.deleted: list[list[str]] = []

    def delete(self, keys: list[str]) -> None:
        self.deleted.append(keys)


class _Db:
    @contextmanager
    def session(self, ctx: Any) -> Iterator[str]:
        yield "conn"


@pytest.fixture
def container(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    fake = SimpleNamespace(state_store=InMemoryStateStore(), deps="deps", storage=_Storage(), db=_Db())
    monkeypatch.setattr(handlers, "_container", lambda: fake)
    metrics: list[str] = []
    monkeypatch.setattr(handlers, "emit_metric", lambda name, value, **_: metrics.append(name))
    fake.metrics = metrics
    return fake


def test_worker_runs_the_step_with_the_requested_language(
    container: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[Any, ...]] = []

    def run_step(step: str, letter_id: str, store: Any, deps: Any, language: str | None) -> Any:
        calls.append((step, letter_id, store, deps, language))
        return SimpleNamespace(degraded=True, facts=None)

    monkeypatch.setattr("letterlens.pipeline.runner.run_step", run_step)
    out = handlers.worker({"step": "explain", "letter_id": "L1", "language": "de"}, None)
    assert calls == [("explain", "L1", container.state_store, "deps", "de")]
    assert out == {"letter_id": "L1", "degraded": True}


def test_worker_reports_the_grounding_rate_after_verify(
    container: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    facts = SimpleNamespace(grounding_rate=0.9)
    monkeypatch.setattr(
        "letterlens.pipeline.runner.run_step",
        lambda *a: SimpleNamespace(degraded=False, facts=facts),
    )
    handlers.worker({"step": "verify", "letter_id": "L1"}, None)
    assert container.metrics == ["GroundingRate"]


def test_status_marks_ready_and_counts_degraded_runs(container: SimpleNamespace) -> None:
    handlers.status({"letter_id": "L1", "degraded": True}, None)
    assert container.state_store.status["L1"] == (LetterStatus.READY, None)
    assert container.metrics == ["PipelineSucceeded", "PipelineDegraded"]


def test_status_marks_failed_with_a_short_error(container: SimpleNamespace) -> None:
    handlers.status({"letter_id": "L1", "failed": True, "error": "X" * 500}, None)
    status, error = container.state_store.status["L1"]
    assert status is LetterStatus.FAILED and error == "X" * 120
    assert container.metrics == ["PipelineFailed"]


def test_retention_purges_in_batches_and_deletes_the_images(
    container: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    batches = iter([(500, ["a.jpg"]), (500, ["b.jpg", "c.jpg"]), (3, [])])
    audits: list[dict[str, Any]] = []
    monkeypatch.setattr("letterlens.db.repo.purge_expired", lambda conn: next(batches))
    monkeypatch.setattr("letterlens.db.repo.audit", lambda conn, *a, details: audits.append(details))
    assert handlers.retention({}, None) == {"deleted": 1003}
    assert container.storage.deleted == [["a.jpg"], ["b.jpg", "c.jpg"], []]
    assert audits == [{"count": 500}, {"count": 500}, {"count": 3}]


# -- Step Functions runner --------------------------------------------------------------------


class _StepFunctions:
    def __init__(self) -> None:
        self.started: list[dict[str, Any]] = []

    def start_execution(self, **kwargs: Any) -> None:
        self.started.append(kwargs)


@pytest.mark.parametrize(
    ("steps", "language", "mode"), [(EXPLAIN_ONLY, "de", "explain"), (None, None, "full")]
)
def test_step_functions_runner_input(steps: Any, language: str | None, mode: str) -> None:
    client = _StepFunctions()
    runner = StepFunctionsRunner("arn:sm", client=client)
    if steps is None:
        runner.start("L1")
    else:
        runner.start("L1", steps, language)
    (call,) = client.started
    import json

    assert call["stateMachineArn"] == "arn:sm"
    assert call["name"].startswith("L1-")
    assert json.loads(call["input"]) == {"letter_id": "L1", "mode": mode, "language": language}


# -- S3 storage ---------------------------------------------------------------------------------


class _S3:
    def __init__(self) -> None:
        self.posts: list[dict[str, Any]] = []
        self.deletes: list[list[str]] = []

    def generate_presigned_post(self, **kwargs: Any) -> dict[str, Any]:
        self.posts.append(kwargs)
        return {"url": "https://bucket", "fields": {"key": kwargs["Key"]}}

    def generate_presigned_url(self, op: str, Params: dict[str, str], ExpiresIn: int) -> str:  # noqa: N803
        return f"https://bucket/{Params['Key']}?op={op}&ttl={ExpiresIn}"

    def delete_objects(self, Bucket: str, Delete: dict[str, Any]) -> None:  # noqa: N803
        self.deletes.append([o["Key"] for o in Delete["Objects"]])


def test_upload_targets_are_limited_to_jpeg_and_size_per_owner_and_letter() -> None:
    s3 = _S3()
    targets = S3Storage("bucket", "eu-central-1", client=s3).upload_targets("u1", "L1", 2)
    assert [t["key"] for t in targets] == ["letters/u1/L1/1.jpg", "letters/u1/L1/2.jpg"]
    for post in s3.posts:
        assert {"Content-Type": "image/jpeg"} in post["Conditions"]
        assert ["content-length-range", 1, MAX_IMAGE_BYTES] in post["Conditions"]
        assert post["ExpiresIn"] <= 600


def test_download_urls_expire() -> None:
    url = S3Storage("bucket", "eu-central-1", client=_S3()).download_url("letters/u1/L1/1.jpg")
    assert url == "https://bucket/letters/u1/L1/1.jpg?op=get_object&ttl=600"


def test_delete_in_chunks_of_1000_and_nothing_for_no_keys() -> None:
    s3 = _S3()
    storage = S3Storage("bucket", "eu-central-1", client=s3)
    storage.delete([f"k{i}" for i in range(2001)])
    assert [len(chunk) for chunk in s3.deletes] == [1000, 1000, 1]
    s3.deletes.clear()
    storage.delete([])
    assert s3.deletes == []
