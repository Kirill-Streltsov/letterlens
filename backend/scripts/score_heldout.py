"""Score the pipeline on held-out real and sample letters that were labelled before any run.

Usage (from backend/; for the live profile set LETTERLENS_LLM_PROVIDER and LETTERLENS_LLM_API_KEY):
    PYTHONPATH=. uv run python scripts/score_heldout.py --profile live <text_dir>

<text_dir> holds one OCR file per letter, <id>.txt, made with tools/review/ocr.swift (or typed
text with "=== page N" markers). Labels and source links: evals/heldout/labels.jsonl. The letters
themselves are not in the repository (docs/ai/evaluation.md, section 9).

Metrics follow evals/run.py, with two changes for real letters:
- Amount recall counts only the amounts the reader must pay or will receive.
- "Not in the letter" is checked against the letter text itself, not against the labels.
"""

import argparse
import contextlib
import json
import math
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from evals.run import make_context
from letterlens.domain import FactStatus, LetterDocument, OcrLine
from letterlens.pipeline import steps as S
from letterlens.pipeline.state import PipelineState

LABELS = Path(__file__).resolve().parent.parent / "evals" / "heldout" / "labels.jsonl"
MONTHS = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]
# A number as printed: "1.097,42", "1.000", "355,00", "5,-", "30". Space is not a thousands
# separator here, so two table cells such as "0,27 115,83" stay two numbers.
NUMBER = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2}|,-)?(?!\d)")
# The same number as OCR prints it with a dot for the decimal comma: "268.84", "1.470.00".
OCR_DOT_NUMBER = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3})*\.\d{2}(?![\d,])")


def document(path: Path) -> LetterDocument:
    lines, page, index = [], 1, 0
    for raw in path.read_text().splitlines():
        if raw.startswith("=== page"):
            page, index = int(raw.split()[-1]), 0
            continue
        text = raw.strip()
        if text and index < 500:
            index += 1
            lines.append(OcrLine(page=page, index=index, text=text[:2000]))
    return LetterDocument(lines=lines, ocr_engine="apple-vision")


def numbers_in(text: str) -> set[Decimal]:
    out = set()
    for m in NUMBER.finditer(text):
        with contextlib.suppress(InvalidOperation):
            out.add(
                Decimal(m.group(0).replace(",-", "").replace(".", "").replace(",", ".")).quantize(
                    Decimal("0.01")
                )
            )
    for m in OCR_DOT_NUMBER.finditer(text):
        head, cents = m.group(0).rsplit(".", 1)
        out.add(Decimal(f"{head.replace('.', '')}.{cents}"))
    return out


def date_in(text: str, d: Any) -> bool:
    month = MONTHS[d.month - 1]
    forms = [
        f"{d.day:02d}.{d.month:02d}.{d.year}",
        f"{d.day}.{d.month}.{d.year}",
        f"{d.day:02d}.{d.month:02d}.{d.year % 100:02d}",
        f"{d.day}. {month} {d.year}",
        f"{d.day}.{month} {d.year}",
    ]
    return any(f in text for f in forms)


def wilson(k: int, n: int) -> str:
    if not n:
        return f"{k}/0"
    z, p = 1.96, k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return f"{k}/{n} = {p:.3f} (95% CI {max(0.0, c - h):.2f}-{min(1.0, c + h):.2f})"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=["offline", "live"], default="offline")
    ap.add_argument("--labels", type=Path, default=LABELS)
    ap.add_argument("--dump", type=Path, help="write the verified facts of each letter here")
    ap.add_argument("text_dir", type=Path)
    args = ap.parse_args()
    labels = [json.loads(x) for x in args.labels.read_text().splitlines() if x.strip()]
    ctx = make_context(args.profile)
    c: dict[str, int] = {}
    issues: list[str] = []
    confidences: list[tuple[float, bool]] = []

    def inc(key: str, value: int = 1) -> None:
        c[key] = c.get(key, 0) + value

    for lab in labels:
        path = args.text_dir / f"{lab['id']}.txt"
        text = path.read_text()
        state = PipelineState(letter_id=lab["id"], owner_id="heldout", document=document(path))
        for step in (S.classify, S.extract, S.verify_step):
            state = step(state, ctx.deps)
        f, cl = state.facts, state.classification
        assert f is not None and cl is not None
        inc("letters")
        inc("degraded", int(state.degraded))
        type_ok = cl.letter_type.value == lab["letter_type"]
        inc("type_ok", int(type_ok))
        confidences.append((cl.confidence, type_ok))
        shown_date = f.letter_date.isoformat() if f.letter_date else ""
        inc("letter_date_ok", int(shown_date == lab["letter_date"]))
        if shown_date != lab["letter_date"]:
            issues.append(f"{lab['id']}: letter date {shown_date!r}, expected {lab['letter_date']!r}")

        expected = {d["date"] for d in lab["deadlines"] if d["kind"] in ("explicit_date", "appointment")}
        shown = {d.due_date.isoformat(): d for d in f.deadlines if d.due_date and not d.is_estimate}
        verified = {k for k, d in shown.items() if d.status is FactStatus.VERIFIED}
        inc("expected_dates", len(expected))
        inc("found_dates", len(expected & set(shown)))
        inc("shown_dates", len(shown))
        inc("verified_dates", len(verified))
        inc("exact_letters", int(set(shown) == expected))
        for k in verified - expected:
            inc("verified_not_deadline")
            inc("verified_date_not_in_letter", int(not date_in(text, shown[k].due_date)))
            issues.append(f"{lab['id']}: verified date {k} is not a deadline: {shown[k].description!r}")
        issues += [f"{lab['id']}: missed deadline {k}" for k in sorted(expected - set(shown))]
        expected_rel = sum(1 for d in lab["deadlines"] if d["kind"] == "relative")
        inc("expected_relative", expected_rel)
        inc("found_relative", min(expected_rel, sum(1 for d in f.deadlines if d.is_estimate)))

        key = {Decimal(a["value"]): a["direction"] for a in lab["amounts"]}
        # One value can be shown several times ("Betrag bisher 143,72" and "Aufhebungssumme 143,72").
        # Every copy counts: a reader who sees "to receive 143,72 €" next to the right copy is misled.
        found: dict[Decimal, list[Any]] = {}
        for a in f.amounts:
            found.setdefault(a.value.quantize(Decimal("0.01")), []).append(a)
        in_letter = numbers_in(text)
        inc("expected_amounts", len(key))
        inc("found_amounts", len(set(key) & set(found)))
        issues += [f"{lab['id']}: missed amount {v} ({key[v]})" for v in sorted(set(key) - set(found))]
        for v, direction in key.items():
            if v in found:
                shown_dirs = [a.direction for a in found[v]]
                ok = direction in shown_dirs and all(
                    d == direction for d in shown_dirs if d in ("to_pay", "to_receive")
                )
                inc("direction_checked")
                inc("direction_ok", int(ok))
                wrong = any(d in ("to_pay", "to_receive") and d != direction for d in shown_dirs)
                inc("direction_wrong", int(wrong))
                inc("direction_withheld", int(not ok and not wrong))
                if not ok:
                    issues.append(f"{lab['id']}: amount {v} shown as {shown_dirs}, expected {direction}")
        for v, copies in found.items():
            for a in copies:
                if a.status is FactStatus.VERIFIED:
                    inc("verified_amounts")
                    if v not in in_letter:
                        inc("verified_amount_not_in_letter")
                        issues.append(
                            f"{lab['id']}: verified amount {v} is not in the letter ({a.description!r})"
                        )
                if v not in key and a.direction in ("to_pay", "to_receive"):
                    inc("other_amounts_as_payment")
                    issues.append(
                        f"{lab['id']}: note: {v} shown as {a.direction} ({a.status.value}), "
                        f"not a labelled payment: {a.description!r}"
                    )
        if args.dump:
            args.dump.mkdir(parents=True, exist_ok=True)
            (args.dump / f"{lab['id']}.json").write_text(f.model_dump_json(indent=1))

    bins: dict[int, list[tuple[float, bool]]] = {}
    for conf, ok in confidences:
        bins.setdefault(min(int(conf * 10), 9), []).append((conf, ok))
    ece = sum(
        len(b) / len(confidences) * abs(sum(o for _, o in b) / len(b) - sum(p for p, _ in b) / len(b))
        for b in bins.values()
    )
    report: dict[str, Any] = {
        "profile": args.profile,
        "letters": c["letters"],
        "degraded_letters": c.get("degraded", 0),
        "letter_type_accuracy": wilson(c.get("type_ok", 0), c["letters"]),
        "letter_type_ece": round(ece, 3),
        "letter_date_accuracy": wilson(c.get("letter_date_ok", 0), c["letters"]),
        "explicit_deadline_recall": wilson(c.get("found_dates", 0), c.get("expected_dates", 0)),
        "explicit_deadline_precision": wilson(c.get("found_dates", 0), c.get("shown_dates", 0)),
        "letters_with_every_deadline_exact": wilson(c.get("exact_letters", 0), c["letters"]),
        "relative_deadline_recall": wilson(c.get("found_relative", 0), c.get("expected_relative", 0)),
        "key_amount_recall": wilson(c.get("found_amounts", 0), c.get("expected_amounts", 0)),
        "direction_accuracy": wilson(c.get("direction_ok", 0), c.get("direction_checked", 0)),
        "direction_shown_wrong": f"{c.get('direction_wrong', 0)} of {c.get('direction_checked', 0)}",
        "direction_withheld": f"{c.get('direction_withheld', 0)} of {c.get('direction_checked', 0)}",
        "verified_dates_that_are_not_deadlines": f"{c.get('verified_not_deadline', 0)} of {c.get('verified_dates', 0)}",
        "verified_dates_not_in_letter": c.get("verified_date_not_in_letter", 0),
        "verified_amounts_not_in_letter": f"{c.get('verified_amount_not_in_letter', 0)} of {c.get('verified_amounts', 0)}",
        "other_amounts_shown_as_payment": c.get("other_amounts_as_payment", 0),
        "issues": issues,
    }
    if args.profile == "live":
        report["llm_calls"] = len(ctx.ledger.calls)
        report["llm_list_price_usd"] = round(sum(x.list_price_usd for x in ctx.ledger.calls), 4)
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
