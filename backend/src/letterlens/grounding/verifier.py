"""Grounding check: every date and amount must occur in its cited source line.

Rule: a value that this module cannot find in the cited line is never shown
as a fact. It gets the state NEEDS_CHECK and a note for the reader.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from letterlens.domain import (
    ExtractedDeadline,
    Extraction,
    FactStatus,
    LetterDocument,
    OcrLine,
    VerifiedAmount,
    VerifiedDeadline,
    VerifiedFacts,
)
from letterlens.extraction.rules import is_internal_document
from letterlens.grounding.deadlines import estimate_deadline, parse_relative_period
from letterlens.grounding.german import (
    find_dates,
    find_money_numbers,
    normalize,
    parse_amount,
    parse_decimal_value,
    parse_iso_date,
    qualified_amounts,
)

NOTE_NOT_IN_SOURCE = "This value was not found in the quoted line. Please check the original."
NOTE_OTHER_LINE = "This value appears in the letter, but not in the quoted line. Please check."
NOTE_ESTIMATE = "Estimated from the period in the letter. Please check the exact date."
NOTE_NO_LETTER_DATE = "The letter date is unknown, so the end of the period cannot be estimated."
NOTE_BEFORE_LETTER = "This date is before the letter date. Please check."
NOTE_NO_DATE = (
    "The letter names a deadline, but no date for it was found in the letter. Please check the original."
)
NOTE_DELIVERY = (
    "The period starts on the delivery date that is written on the envelope (formal delivery). "
    "This estimate uses the letter date. Please check the envelope."
)
_DELIVERY = re.compile(r"\bzustellung\b|\bzugestellt\b", re.IGNORECASE)
# Lines that state an assessed total or an amount already withheld or paid. OCR often garbles
# "festgesetzt werden" (for example "restgesetzt weraen"), so the first letter is not checked.
_ASSESSED_LINE = re.compile(
    r"\w?estgesetzt\s+wer\w*|ab\s+steuerabzug|bereits\s+gezahlt|anzurechnen|geleistete\s+vorauszahlung",
    re.IGNORECASE,
)

_HEADER_LINES = 20
# "Berlin, 25. Januar 2023" | "Frankfurt am Main, den 03.06.2025", also inside a merged OCR row.
_PLACE_DATE = re.compile(r"[A-ZÄÖÜ][\wäöüß .-]{1,40},\s*(?:den\s+)?\d{1,2}\.")
_SIGNED_NUMBER = re.compile(r"([-−]\s?|(?<![\d.,]))(\d{1,3}(?:\.\d{3})*(?:[.,]\d{2}))(?![\d])")
_DATE_AT_END = re.compile(r"\d{1,2}\.\s?(?:\d{1,2}\.|[A-Za-zäÄöÖüÜ]+\.?)\s?\d{2,4}\W*$")
# Dates in the header that are not the letter's own date: a delivery stamp, the reader's request,
# an earlier decision ("Bewilligung (B) / Änderung (Ä) vom 28.10.2015"), a birth date.
_NOT_LETTER_DATE = re.compile(
    r"zugestellt|zustellung|eingegangen|\beingang\b|geboren|\bgeb\.|"
    r"\bihr\w*\s+(?:schreiben|nachricht|antrag|anfrage|e-?mail|widerspruch|zeichen)|"
    r"(?:bewilligung|änderung|antrag|anhörung|schreiben|widerspruch|anfrage|e-?mail|nachricht)\b.{0,12}\bvom\b",
    re.IGNORECASE,
)

# A period, not a single date: "Zeitraum: 01.10.2016 - 31.10.2016", "vom 1. Oktober bis ...".
_PERIOD = re.compile(r"zeitraum|\bbis\b|\S\s+[-–]\s*\d", re.IGNORECASE)

NOTE_DIRECTION_UNCLEAR = (
    "The letter does not say clearly next to this amount whether you pay it or receive it. "
    "Please check the original."
)
NOTE_APPROXIMATE = "The letter gives this amount only approximately. Please check the original."
NOTE_LIMIT = "This is a limit named in the letter (for example 'up to' or 'at least'), not a set amount."
NOTE_NOT_A_DEADLINE = (
    "This date is in the letter, but the letter does not say clearly that it is a deadline. Please check."
)
NOTE_LETTER_DATE_UNSURE = (
    "The date of the letter is not certain, so the end of the period is not calculated. "
    "Please check the original."
)
# Words that say what an amount is. The check looks at the amount's line and the two lines above.
# Golden set: all 148 payments keep their direction; a flipped direction passes in 10 of 148.
_PAY_WORDS = re.compile(
    r"zu zahlen|zahlen sie|bitte zahlen|zahlungsaufforderung|überweisen sie|bitte überweisen|"
    r"zu überweisen|erstattungsbetrag|aufhebungssumme|zu erstatten|zurückzuzahlen|zurückzahlen|"
    r"rückforderung|nachzahlung|nachforderung|forderung|\boffen\b|rückstand|zahlbar|fällig|"
    r"mahngebühr|säumniszuschlag|geldbuße|verwarnungsgeld|gebühr|kosten|erhöht sich|miete|"
    r"beitrag|steuer|zahlung|abschlag|vorauszahlung",
    re.IGNORECASE,
)
_RECEIVE_WORDS = re.compile(
    r"zahlen wir|überweisen wir|wird ihnen|werden ihnen|erhalten sie|bewillige|bewilligt|gewährt|ausgezahlt|"
    r"auszahlung|zahlbetrag|gutschrift|guthaben|erstattung(?!sbetrag)|erstatten wir|monatlich",
    re.IGNORECASE,
)
# Words that say a date is something the reader must do or attend. The check looks at the cited
# line and the line above. Golden set: 99 of 99 deadlines pass; held-out set: 12 of 12.
_DEADLINE_WORDS = re.compile(
    r"\bbis\b|spätestens|fällig|frist|termin|innerhalb|binnen|\buhr\b|vorzulegen|einzureichen|"
    r"nachzureichen|zu zahlen|zahlen sie|zahlung|einladung|vorsprache|melden|äußern|stellungnahme|"
    r"abgabe|zu entrichten|einzulegen",
    re.IGNORECASE,
)


def _valid_ids(ids: list[str], lines: dict[str, OcrLine]) -> list[str]:
    return [i for i in dict.fromkeys(ids) if i in lines]


def _text(ids: list[str], lines: dict[str, OcrLine]) -> str:
    return "\n".join(lines[i].text for i in ids)


def _with_context(ids: list[str], lines: dict[str, OcrLine], before: int) -> str:
    """The cited lines plus up to ``before`` lines above each one on the same page.

    German letters often put the meaning one or two lines above the number:
    "Die Miete erhöht sich ab dem 01.12.2026" / "auf 884,47 €".
    """
    order = list(lines)
    picked: list[str] = []
    for i in ids:
        pos = order.index(i)
        for j in range(max(0, pos - before), pos + 1):
            if lines[order[j]].page == lines[i].page and order[j] not in picked:
                picked.append(order[j])
    return _text(picked, lines)


def _printed_negative(value: Decimal, text: str) -> bool:
    """True if ``value`` appears in ``text`` only with a minus sign in front ("-54,00 €")."""
    signs = [
        m.group(1) for m in _SIGNED_NUMBER.finditer(normalize(text)) if parse_amount(m.group(2)) == value
    ]
    return bool(signs) and all(sign.strip() in {"-", "−"} for sign in signs)


def _could_be_letter_date(text: str) -> bool:
    """False for a line whose date belongs to something else: a delivery, a request, a period."""
    return not (_NOT_LETTER_DATE.search(text) or _PERIOD.search(text) or len(find_dates(text)) > 1)


def _has_letter_date_hint(text: str) -> bool:
    return bool(_PLACE_DATE.search(text) or re.search(r"\bdatum\b", text, re.IGNORECASE))


def _is_letter_date_line(line: OcrLine) -> bool:
    """A line that can carry the letter's own date: "Datum" or "Ort, den" anywhere, or in the
    page header a date that stands alone or ends the line (the right-hand column of the head)."""
    text = line.text
    if not _could_be_letter_date(text):
        return False
    if _has_letter_date_hint(text):
        return True
    rest = re.sub(r"\d{1,2}\.\s?(?:\d{1,2}\.|[A-Za-zäÄöÖüÜ]+\.?)\s?\d{2,4}", "", text)
    alone = len(rest.strip(" ,.:-")) <= 25
    return line.index <= _HEADER_LINES and (alone or bool(_DATE_AT_END.search(text)))


def _verify_letter_date(
    extraction: Extraction, doc: LetterDocument, lines: dict[str, OcrLine]
) -> tuple[date | None, FactStatus]:
    proposed = parse_iso_date(extraction.letter_date.value)
    ids = [i for i in _valid_ids(extraction.letter_date.line_ids, lines) if _is_letter_date_line(lines[i])]
    if proposed is not None and proposed in find_dates(_text(ids, lines)):
        return proposed, FactStatus.VERIFIED
    # Fallback: a header line with a date hint, for example "Datum: 03.11.2026".
    for line in doc.lines[:_HEADER_LINES]:
        lowered = line.text.lower()
        if lowered.strip() == "empfangsbekenntnis":
            break  # the receipt form below has the reader's date, not the letter date
        dates = find_dates(line.text)
        if dates and _has_letter_date_hint(line.text) and _could_be_letter_date(line.text):
            return dates[0], FactStatus.NEEDS_CHECK
    # No letter date is better than a guessed one: a letter without a date (or a date that only
    # names an earlier decision, a delivery or the reader's own request) shows none. Held-out
    # letters, 30 November 2026: the model took "Bewilligung vom 28.10.2015" and a delivery stamp.
    return None, FactStatus.NEEDS_CHECK


def _verify_deadline(
    idx: int,
    item: ExtractedDeadline,
    letter_date: date | None,
    doc_dates: set[date],
    lines: dict[str, OcrLine],
    letter_date_confirmed: bool = True,
) -> VerifiedDeadline:
    ids = _valid_ids(item.line_ids, lines)
    cited = _text(ids, lines)
    common = {
        "id": f"d{idx}",
        "description": item.description.strip()[:300],
        "line_ids": ids,
        "source_text": cited or None,
    }

    explicit = parse_iso_date(item.date) if item.kind != "relative" else None
    if explicit is not None and explicit not in doc_dates:
        # The model wrote a date that is nowhere in the letter, for example "bis zum TT.MM.2015"
        # read as a real date, or a period it computed itself. Never show it. If the cited line
        # names a period, estimate it with the documented rule instead.
        if parse_relative_period(cited) is None:
            return VerifiedDeadline(
                due_date=None, status=FactStatus.NEEDS_CHECK, is_estimate=False, note=NOTE_NO_DATE, **common
            )
        explicit = None
    if explicit is not None:
        if explicit in find_dates(cited) and _DEADLINE_WORDS.search(_with_context(ids, lines, 1)):
            status, note = FactStatus.VERIFIED, None
        elif explicit in find_dates(cited):
            # The date is there, but nothing near it says it is a deadline: it may be the date of
            # an earlier decision or the start of a period. Shown, but not as a fact.
            status, note = FactStatus.NEEDS_CHECK, NOTE_NOT_A_DEADLINE
        elif explicit in doc_dates:
            status, note = FactStatus.NEEDS_CHECK, NOTE_OTHER_LINE
        else:
            status, note = FactStatus.NEEDS_CHECK, NOTE_NOT_IN_SOURCE
        if letter_date is not None and explicit < letter_date:
            status, note = FactStatus.NEEDS_CHECK, NOTE_BEFORE_LETTER
        return VerifiedDeadline(due_date=explicit, status=status, is_estimate=False, note=note, **common)

    # Relative deadline: the period text must be in the cited line.
    period = parse_relative_period(cited) or (
        parse_relative_period(item.relative_expression or "") if not cited else None
    )
    if period is None:
        return VerifiedDeadline(
            due_date=None,
            status=FactStatus.NEEDS_CHECK,
            is_estimate=True,
            note=NOTE_NOT_IN_SOURCE,
            **common,
        )
    if letter_date is None or not letter_date_confirmed:
        # An estimate is only as good as its start. A letter date that is only "please check"
        # would turn one uncertain date into a second one, so no date is calculated.
        return VerifiedDeadline(
            due_date=None,
            status=FactStatus.NEEDS_CHECK,
            is_estimate=True,
            note=NOTE_NO_LETTER_DATE if letter_date is None else NOTE_LETTER_DATE_UNSURE,
            **common,
        )
    estimate = estimate_deadline(period, letter_date)
    return VerifiedDeadline(
        due_date=estimate.due_date,
        status=FactStatus.NEEDS_CHECK,
        is_estimate=True,
        rule=estimate.rule,
        note=NOTE_DELIVERY if _DELIVERY.search(cited) else NOTE_ESTIMATE,
        **common,
    )


def verify(extraction: Extraction, doc: LetterDocument) -> VerifiedFacts:
    from letterlens.safety.guardrail import neutralize_injections

    # Lines that look like instructions to a model are never a valid source.
    _, suspicious = neutralize_injections(doc)
    lines = {k: v for k, v in doc.line_map().items() if k not in suspicious}
    trusted_text = "\n".join(line.text for line in lines.values())
    doc_dates = set(find_dates(trusted_text))
    doc_amounts = set(find_money_numbers(trusted_text))
    letter_date, letter_date_status = _verify_letter_date(extraction, doc, lines)

    if is_internal_document(doc):
        # A staff circular names dates and tasks for employees. The model does not always see
        # this (live evaluation, November 2026), so the code removes them for every extractor.
        extraction = extraction.model_copy(update={"deadlines": [], "required_actions": []})

    deadlines: list[VerifiedDeadline] = []
    seen_deadlines: set[tuple[object, str]] = set()
    for item in extraction.deadlines:
        verified = _verify_deadline(
            len(deadlines) + 1,
            item,
            letter_date,
            doc_dates,
            lines,
            letter_date_confirmed=letter_date_status is FactStatus.VERIFIED,
        )
        key = (verified.due_date, ",".join(verified.line_ids))
        if key in seen_deadlines:
            continue
        seen_deadlines.add(key)
        deadlines.append(verified)

    amounts: list[VerifiedAmount] = []
    seen_amounts: set[tuple[Decimal, str]] = set()
    for amt in extraction.amounts:
        value = parse_decimal_value(amt.value)
        if value is None:
            continue
        ids = _valid_ids(amt.line_ids, lines)
        if value in find_money_numbers(_text(ids, lines)):
            status, note = FactStatus.VERIFIED, None
        elif value in doc_amounts:
            status, note = FactStatus.NEEDS_CHECK, NOTE_OTHER_LINE
        else:
            # An amount that is nowhere in the letter (a blank "_ EUR" read as 0.00, a percentage
            # read as money, a sum the model computed) is not shown at all.
            continue
        direction = amt.direction if amt.direction in {"to_pay", "to_receive"} else "info"
        source_lines = [lines[i].text for i in ids if value in find_money_numbers(lines[i].text)]
        if direction == "to_pay" and source_lines and all(_ASSESSED_LINE.search(t) for t in source_lines):
            # An assessed total or a withheld amount is not a payment request. Saying "pay 52,112 EUR"
            # when 441 EUR are due would frighten the reader, so the code corrects the model here.
            direction = "info"
        source_ids = [i for i in ids if value in find_money_numbers(lines[i].text)] or ids
        context = _with_context(source_ids, lines, 2)
        words = {"to_pay": _PAY_WORDS, "to_receive": _RECEIVE_WORDS}.get(direction)
        if direction == "to_pay" and _printed_negative(value, _text(source_ids, lines)):
            # "Gutschrift ... fällig am 15.03.2024 -54,00 €": a credit, whatever the line says next.
            direction, note = "info", note or NOTE_DIRECTION_UNCLEAR
        elif words is not None and not words.search(context):
            # "To pay" or "to receive" is the model's reading. It is shown only when the letter says
            # so next to the amount. Held-out letters, 30 November 2026: in a Jobcenter hearing,
            # "Betrag (bisher) 143,72" (the old benefit) was shown as money to receive, although
            # the letter asks whether the reader must pay 143,72 back.
            direction, note = "info", note or NOTE_DIRECTION_UNCLEAR
        qualifier = qualified_amounts(_text(source_ids, lines)).get(value)
        if qualifier == "approximate":  # "fast 3.700 Euro" is not 3,700.00 EUR
            status, note = FactStatus.NEEDS_CHECK, NOTE_APPROXIMATE
        elif qualifier == "limit":  # "Geldbuße bis zu 2.000 €" is not a sum to pay
            status, note, direction = FactStatus.NEEDS_CHECK, NOTE_LIMIT, "info"
        amount_key = (value, direction)
        if amount_key in seen_amounts:
            continue
        seen_amounts.add(amount_key)
        amounts.append(
            VerifiedAmount(
                id=f"a{len(amounts) + 1}",
                value=value,
                currency=(amt.currency or "EUR").upper()[:3],
                direction=direction,
                status=status,
                description=amt.description.strip()[:300],
                line_ids=ids,
                note=note,
            )
        )

    checkable = [d for d in deadlines if not d.is_estimate] + amounts
    verified_count = sum(1 for f in checkable if f.status is FactStatus.VERIFIED)
    if extraction.letter_date.value:
        checkable_count = len(checkable) + 1
        verified_count += letter_date_status is FactStatus.VERIFIED
    else:
        checkable_count = len(checkable)
    rate = verified_count / checkable_count if checkable_count else 1.0

    return VerifiedFacts(
        sender=extraction.sender.model_copy(
            update={"line_ids": _valid_ids(extraction.sender.line_ids, lines)}
        ),
        subject=extraction.subject.model_copy(
            update={"line_ids": _valid_ids(extraction.subject.line_ids, lines)}
        ),
        letter_date=letter_date,
        letter_date_status=letter_date_status,
        reference_numbers=[
            r.model_copy(update={"line_ids": _valid_ids(r.line_ids, lines)})
            for r in extraction.reference_numbers
            if r.value.strip() and r.value in _text(_valid_ids(r.line_ids, lines), lines)
        ],
        deadlines=deadlines,
        amounts=amounts,
        required_actions=[
            a.model_copy(update={"line_ids": _valid_ids(a.line_ids, lines)})
            for a in extraction.required_actions
        ],
        grounding_rate=round(rate, 4),
    )
