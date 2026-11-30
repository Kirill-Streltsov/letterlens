"""Compare Mistral models per task: quality and cost per letter.

Usage (from backend/, LETTERLENS_LLM_API_KEY set):
    PYTHONPATH=. uv run python scripts/compare_models.py extract MODEL OUT_DIR HELDOUT_TEXT_DIR
    PYTHONPATH=. uv run python scripts/compare_models.py prepare OUT_DIR TEXT_DIR [TEXT_DIR ...]
    PYTHONPATH=. uv run python scripts/compare_models.py explain MODEL OUT_DIR
    PYTHONPATH=. uv run python scripts/compare_models.py judge MODEL OUT_DIR JUDGE_MODEL

extract  extraction on the golden set (137) and the held-out real letters (21, twice), plus the
         question guard (96 questions). Only the given model answers: no fallback model.
prepare  classify, extract (current production model) and retrieve once for the explanation test.
explain  English explanation plus translations (uk, ar, tr) with the given model, on the prepared
         letters. Only the given model answers.
judge    a fixed judge model scores the English explanations against the letter, back-translates
         and scores every translation, and checks the key points of the hand-written letters.

Costs are computed from the token counts with PRICES below (USD per million tokens, Mistral price
page, 30 November 2026), not with letterlens.llm.pricing, which does not list every model here.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, ClassVar

import httpx
from pydantic import Field

from evals.handwritten import HANDWRITTEN, KEY_POINTS
from evals.judge import JudgeScore
from evals.run import JUDGE_SYSTEM, Context, judge_keypoints, load_golden, suite_extraction, suite_guardrail
from letterlens.config import Settings
from letterlens.domain import Frozen
from letterlens.llm import Gateway, InMemoryLedger, Task
from letterlens.llm import prompts as P
from letterlens.llm.outputs import BackTranslation
from letterlens.llm.providers.openai_compat import OpenAICompatibleProvider
from letterlens.ml.classifier import default_model
from letterlens.pipeline import steps as S
from letterlens.pipeline.state import PipelineState
from letterlens.pipeline.steps import PipelineDeps
from letterlens.rag.retriever import HybridRetriever
from letterlens.synthetic import to_document

PRICES = {
    "ministral-3b-2512": (0.10, 0.10),
    "ministral-8b-2512": (0.15, 0.15),
    "ministral-14b-2512": (0.20, 0.20),
    "mistral-small-2603": (0.15, 0.60),
    "mistral-large-4": (0.70, 2.10),
    "mistral-medium-2604": (1.50, 7.50),
}
LANGS = ["uk", "ar", "tr"]


def cost(model: str, tin: int, tout: int) -> float:
    pin, pout = PRICES[model]
    return (tin * pin + tout * pout) / 1e6


class BenchProvider(OpenAICompatibleProvider):
    """The production adapter, plus what reasoning models need: Mistral Large 4 always reasons
    (lowest setting "low") and returns its content as a list of thinking and text parts. The
    production adapter expects a string; this one keeps only the text parts. Reasoning tokens are
    billed as output tokens and are counted."""

    REASONING: ClassVar[dict[str, str]] = {"mistral-large-4": "low"}

    def _post(self, path: str, payload: dict[str, Any], timeout: float) -> httpx.Response:
        if payload.get("model") in self.REASONING:
            payload = payload | {"reasoning_effort": self.REASONING[payload["model"]]}
        response = super()._post(path, payload, timeout)
        body = response.json()
        for choice in body.get("choices", []):
            content = choice.get("message", {}).get("content")
            if isinstance(content, list):
                choice["message"]["content"] = "".join(
                    part.get("text", "") for part in content if part.get("type") == "text"
                )
        headers = {"x-request-id": response.headers.get("x-request-id", "")}
        return httpx.Response(response.status_code, json=body, headers=headers)


def context(**models: str) -> Context:
    model = next(iter(models.values()))
    settings = Settings(
        llm_provider="mistral",
        llm_fallback_models=[model],
        monthly_llm_budget_usd=1000,
        user_daily_token_budget=10**9,
        **models,
    )
    ledger = InMemoryLedger()
    key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
    gateway = Gateway(BenchProvider("mistral", settings.llm_base_url, key), settings, ledger)
    return Context(settings, PipelineDeps(gateway, HybridRetriever(), default_model()), "mistral", ledger)


def ledger_summary(ctx: Context, model: str, start: int = 0) -> dict[str, Any]:
    calls = ctx.ledger.calls[start:]
    ok = [c for c in calls if c.ok]
    tin, tout = sum(c.input_tokens for c in ok), sum(c.output_tokens for c in ok)
    bad_tin = sum(c.input_tokens for c in calls if not c.ok)
    bad_tout = sum(c.output_tokens for c in calls if not c.ok)
    return {
        "calls_ok": len(ok),
        "calls_failed": len(calls) - len(ok),
        "failed_errors": sorted({c.error or "" for c in calls if not c.ok}),
        "input_tokens": tin,
        "output_tokens": tout,
        # failed schema attempts are billed too
        "usd": round(cost(model, tin + bad_tin, tout + bad_tout), 5),
        "mean_latency_ms": round(sum(c.latency_ms for c in ok) / len(ok)) if ok else 0,
        "max_latency_ms": max((c.latency_ms for c in ok), default=0),
    }


# ----------------------------------------------------------------------------------------------
# extract
# ----------------------------------------------------------------------------------------------


def cmd_extract(model: str, out: Path, heldout_dir: Path) -> None:
    import scripts.score_heldout as H

    result: dict[str, Any] = {"model": model}
    ctx = context(llm_model_extract=model, llm_model_guard=model)

    start = len(ctx.ledger.calls)
    golden = suite_extraction(ctx, load_golden())
    golden["cost"] = ledger_summary(ctx, model, start)
    result["golden"] = golden

    for run in (1, 2):
        start = len(ctx.ledger.calls)
        H.make_context = lambda _profile: ctx  # type: ignore[assignment]
        buf = io.StringIO()
        argv = sys.argv
        sys.argv = ["score_heldout", "--profile", "live", str(heldout_dir)]
        try:
            with contextlib.redirect_stdout(buf):
                H.main()
        finally:
            sys.argv = argv
        report = json.loads(buf.getvalue())
        report.pop("llm_calls", None)
        report.pop("llm_list_price_usd", None)
        report["cost"] = ledger_summary(ctx, model, start)
        result[f"heldout_run{run}"] = report

    start = len(ctx.ledger.calls)
    try:
        guard = suite_guardrail(ctx)
    except Exception as exc:
        guard = {"error": repr(exc)}
    guard["cost"] = ledger_summary(ctx, model, start)
    result["guard"] = guard
    (out / f"extract-{model}.json").write_text(json.dumps(result, indent=1, default=str, ensure_ascii=False))


# ----------------------------------------------------------------------------------------------
# prepare / explain
# ----------------------------------------------------------------------------------------------


def cmd_prepare(out: Path, dirs: list[Path]) -> None:
    import scripts.score_heldout as H

    ctx = context(llm_model_extract="mistral-small-2603")
    states: list[dict[str, Any]] = []
    letters: list[tuple[str, Any, str]] = []
    for d in dirs:
        for path in sorted(d.glob("*.txt")):
            if (
                sum(1 for x in path.read_text().splitlines() if x.strip() and not x.startswith("=== page"))
                < 5
            ):
                continue  # empty OCR (scanned image without text)
            letters.append((path.stem, H.document(path), "real"))
    by_id = {x.id: x for x in HANDWRITTEN}
    for letter_id in KEY_POINTS:
        letters.append((letter_id, to_document(by_id[letter_id]), "handwritten"))
    for letter_id, doc, subset in letters:
        state = PipelineState(letter_id=letter_id, owner_id=f"cmp-{letter_id}", document=doc)
        for step in (S.classify, S.extract, S.verify_step, S.retrieve):
            state = step(state, ctx.deps)
        states.append({"subset": subset, "state": state.model_dump(mode="json")})
        print(letter_id, "degraded" if state.degraded else "ok", flush=True)
    (out / "prepared.json").write_text(json.dumps(states, ensure_ascii=False))


class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.records: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        keys = (
            "letter_id",
            "language",
            "error",
            "dropped",
            "dropped_advisory",
            "dropped_numbers",
            "dropped_uncited",
        )
        self.records.append(
            {"msg": record.getMessage()} | {k: getattr(record, k) for k in keys if hasattr(record, k)}
        )


def cmd_explain(model: str, out: Path) -> None:
    prepared = json.loads((out / "prepared.json").read_text())
    ctx = context(llm_model_explain=model)
    collect = _Collect()
    logging.getLogger("letterlens.pipeline.steps").addHandler(collect)
    logging.getLogger("letterlens.pipeline.steps").setLevel(logging.INFO)
    results: dict[str, Any] = {}
    for item in prepared:
        state = PipelineState.model_validate(item["state"])
        start, logs_start, t0 = len(ctx.ledger.calls), len(collect.records), time.time()
        state = S.explain(state, ctx.deps, "en")
        en_calls = len(ctx.ledger.calls)
        for lang in LANGS:
            if state.explanations.get("en") and state.explanations["en"].model != "template":
                state = S.explain(state, ctx.deps, lang)
        calls = ctx.ledger.calls[start:]

        def summ(cs: list[Any]) -> dict[str, Any]:
            tin = sum(c.input_tokens for c in cs)
            tout = sum(c.output_tokens for c in cs)
            return {
                "calls": len(cs),
                "failed": sum(not c.ok for c in cs),
                "in": tin,
                "out": tout,
                "usd": round(cost(model, tin, tout), 6),
                "latency_ms": sum(c.latency_ms for c in cs),
            }

        results[state.letter_id] = {
            "subset": item["subset"],
            "degraded": state.degraded,
            "explanations": {k: v.model_dump(mode="json") for k, v in state.explanations.items()},
            "english": summ(ctx.ledger.calls[start:en_calls]),
            "translations": summ(ctx.ledger.calls[en_calls:]),
            "per_task": [
                {
                    "task": c.task.value,
                    "ok": c.ok,
                    "in": c.input_tokens,
                    "out": c.output_tokens,
                    "error": c.error,
                    "latency_ms": c.latency_ms,
                }
                for c in calls
            ],
            "logs": collect.records[logs_start:],
            "seconds": round(time.time() - t0, 1),
        }
        print(state.letter_id, flush=True)
    (out / f"explain-{model}.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))


# ----------------------------------------------------------------------------------------------
# judge
# ----------------------------------------------------------------------------------------------


class QualityScore(Frozen):
    accuracy: int = Field(ge=1, le=5)
    completeness: int = Field(ge=1, le=5)
    clarity: int = Field(ge=1, le=5)
    errors: list[str]
    missing: list[str]


QUALITY_JUDGE = """You review an explanation of a German official letter, written in simple English
for a reader who does not speak German well. You get the letter (OCR text, numbered lines), and the
explanation the reader will see (headline, summary sentences, next steps).

Score three things from 1 to 5:
- accuracy: 5 = every statement matches the letter; 3 = a minor inaccuracy that would not mislead the
  reader; 1 = a wrong fact (sender, amount, date, deadline, who pays whom, what the letter decides or
  asks) or an invented fact.
- completeness: 5 = the reader learns everything important: who wrote, what the letter decides or
  asks, any amount to pay or receive, any deadline or appointment, and what happens if they do
  nothing; 3 = one important point is missing; 1 = the main point is missing.
- clarity: 5 = short plain sentences a learner of English understands; 3 = understandable but heavy
  or full of German terms without explanation; 1 = confusing.
List each wrong statement in "errors" and each missing important point in "missing" (empty lists if
none). Judge only against the letter; do not reward length. Return JSON only."""


def explanation_text(exp: dict[str, Any]) -> str:
    lines = [f"Headline: {exp['headline']}", f"Kind of letter: {exp['letter_kind']}", "Summary:"]
    lines += [f"- {s['text']}" for s in exp["summary"]]
    lines += ["Next steps:"] + [f"- {s['text']}" for s in exp["next_steps"]]
    labels = list(exp.get("deadline_labels", {}).values()) + list(exp.get("amount_labels", {}).values())
    if labels:
        lines += ["Labels of the dates and amounts shown below the text:"] + [f"- {x}" for x in labels]
    return "\n".join(lines)


def cmd_judge(model: str, out: Path, judge: str) -> None:
    prepared = {x["state"]["letter_id"]: x for x in json.loads((out / "prepared.json").read_text())}
    results = json.loads((out / f"explain-{model}.json").read_text())
    ctx = context(llm_model_guard=judge)
    gw = ctx.deps.gateway
    scored: dict[str, Any] = {}
    for letter_id, r in results.items():
        en = r["explanations"].get("en")
        row: dict[str, Any] = {"subset": r["subset"]}
        if not en or en["model"] == "template":
            row["degraded"] = True
            scored[letter_id] = row
            continue
        state = PipelineState.model_validate(prepared[letter_id]["state"])
        letter = state.document.as_numbered_text()
        q = gw.generate(
            Task.GUARD,
            QualityScore,
            QUALITY_JUDGE,
            f"<letter>\n{letter}\n</letter>\n\n<explanation>\n{explanation_text(en)}\n</explanation>",
            "quality-judge-v1",
            max_tokens=1200,
        )
        row["quality"] = q.model_dump()
        reference = " ".join(s["text"] for s in en["summary"])
        row["faithfulness"] = {}
        for lang in LANGS:
            exp = r["explanations"].get(lang)
            if not exp:
                row["faithfulness"][lang] = None
                continue
            target = " ".join(s["text"] for s in exp["summary"])
            back = gw.generate(
                Task.BACKTRANSLATE,
                BackTranslation,
                P.BACKTRANSLATE_SYSTEM,
                target,
                P.BACKTRANSLATE_VERSION,
                max_tokens=1500,
            )
            score = gw.generate(
                Task.GUARD,
                JudgeScore,
                JUDGE_SYSTEM,
                f"A: {reference}\n\nB: {back.text}",
                "judge-v1",
                max_tokens=400,
            )
            row["faithfulness"][lang] = {
                "score": score.score,
                "issues": score.issues,
                "aligned": len(exp["summary"]) == len(en["summary"]),
            }
        if letter_id in KEY_POINTS:
            text = " ".join([en["headline"]] + [s["text"] for s in en["summary"]])
            verdicts = judge_keypoints(gw, text, KEY_POINTS[letter_id])
            row["keypoints"] = {"hit": sum(verdicts), "total": len(verdicts)}
        scored[letter_id] = row
        print(letter_id, row["quality"]["accuracy"], row["quality"]["completeness"], flush=True)
    summary = ledger_summary(ctx, judge)
    (out / f"judge-{model}-by-{judge}.json").write_text(
        json.dumps({"judge_cost": summary, "letters": scored}, ensure_ascii=False, indent=1)
    )


def main() -> None:
    cmd, *args = sys.argv[1:]
    if not os.environ.get("LETTERLENS_LLM_API_KEY"):
        sys.exit("set LETTERLENS_LLM_API_KEY")
    if cmd == "extract":
        cmd_extract(args[0], Path(args[1]), Path(args[2]))
    elif cmd == "prepare":
        cmd_prepare(Path(args[0]), [Path(a) for a in args[1:]])
    elif cmd == "explain":
        cmd_explain(args[0], Path(args[1]))
    elif cmd == "judge":
        cmd_judge(args[0], Path(args[1]), args[2])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
