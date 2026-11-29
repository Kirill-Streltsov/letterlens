from datetime import date
from decimal import Decimal

from letterlens.domain import (
    ExtractedAmount,
    ExtractedDate,
    ExtractedDeadline,
    ExtractedReference,
    ExtractedText,
    Extraction,
    FactStatus,
    LetterDocument,
    OcrLine,
)
from letterlens.grounding.verifier import (
    NOTE_APPROXIMATE,
    NOTE_DIRECTION_UNCLEAR,
    NOTE_LETTER_DATE_UNSURE,
    NOTE_LIMIT,
    NOTE_NO_DATE,
    NOTE_NOT_IN_SOURCE,
    NOTE_OTHER_LINE,
    verify,
)

LINES = [
    "Finanzamt Bochum-Mitte",
    "Steuernummer: 123/456/78901",
    "Datum: 10.03.2026",
    "Nachzahlung: 1.523,00 €",
    "Bitte zahlen Sie den Betrag bis zum 14.04.2026.",
    "Der Einspruch ist innerhalb eines Monats nach Bekanntgabe einzulegen.",
]
DOC = LetterDocument(lines=[OcrLine(page=1, index=i, text=t) for i, t in enumerate(LINES, 1)])


def extraction(**overrides: object) -> Extraction:
    base: dict[str, object] = {
        "sender": ExtractedText(value="Finanzamt Bochum-Mitte", line_ids=["p1-l1"]),
        "subject": ExtractedText(value=None, line_ids=[]),
        "letter_date": ExtractedDate(value="2026-03-10", line_ids=["p1-l3"]),
        "reference_numbers": [
            ExtractedReference(label="Steuernummer", value="123/456/78901", line_ids=["p1-l2"])
        ],
        "deadlines": [
            ExtractedDeadline(
                kind="explicit_date",
                date="2026-04-14",
                relative_expression=None,
                description="Pay",
                line_ids=["p1-l5"],
            ),
            ExtractedDeadline(
                kind="relative",
                date=None,
                relative_expression="innerhalb eines Monats nach Bekanntgabe",
                description="Objection",
                line_ids=["p1-l6"],
            ),
        ],
        "amounts": [
            ExtractedAmount(
                value="1523.00", currency="EUR", description="Due", direction="to_pay", line_ids=["p1-l4"]
            )
        ],
        "required_actions": [],
    }
    base.update(overrides)
    return Extraction(**base)  # type: ignore[arg-type]


def test_grounded_facts_are_verified() -> None:
    facts = verify(extraction(), DOC)
    assert facts.letter_date == date(2026, 3, 10)
    assert facts.letter_date_status is FactStatus.VERIFIED
    pay, objection = facts.deadlines
    assert pay.status is FactStatus.VERIFIED and pay.due_date == date(2026, 4, 14)
    assert objection.is_estimate and objection.status is FactStatus.NEEDS_CHECK
    assert objection.due_date == date(2026, 4, 16)
    assert facts.amounts[0].value == Decimal("1523.00")
    assert facts.amounts[0].status is FactStatus.VERIFIED
    assert facts.grounding_rate == 1.0


def test_hallucinated_date_needs_check() -> None:
    wrong = ExtractedDeadline(
        kind="explicit_date",
        date="2026-04-20",
        relative_expression=None,
        description="Pay",
        line_ids=["p1-l5"],
    )
    facts = verify(extraction(deadlines=[wrong]), DOC)
    # A date that is nowhere in the letter is not shown at all, not even as "please check".
    assert facts.deadlines[0].status is FactStatus.NEEDS_CHECK
    assert facts.deadlines[0].due_date is None
    assert facts.deadlines[0].note == NOTE_NO_DATE
    assert facts.grounding_rate < 1.0


def test_wrong_line_citation_needs_check() -> None:
    misplaced = ExtractedAmount(
        value="1523.00", currency="EUR", description="Due", direction="to_pay", line_ids=["p1-l1"]
    )
    facts = verify(extraction(amounts=[misplaced]), DOC)
    assert facts.amounts[0].status is FactStatus.NEEDS_CHECK
    assert facts.amounts[0].note == NOTE_OTHER_LINE


def test_unknown_line_ids_are_dropped() -> None:
    bad = ExtractedAmount(
        value="1523.00", currency="EUR", description="Due", direction="to_pay", line_ids=["p9-l99"]
    )
    facts = verify(extraction(amounts=[bad]), DOC)
    assert facts.amounts[0].line_ids == []
    assert facts.amounts[0].status is FactStatus.NEEDS_CHECK


def test_relative_deadline_must_be_in_cited_line() -> None:
    invented = ExtractedDeadline(
        kind="relative",
        date=None,
        relative_expression="innerhalb von zwei Wochen",
        description="Reply",
        line_ids=["p1-l4"],
    )
    facts = verify(extraction(deadlines=[invented]), DOC)
    assert facts.deadlines[0].due_date is None
    assert facts.deadlines[0].note == NOTE_NOT_IN_SOURCE


def test_reference_not_in_letter_is_dropped() -> None:
    fake_ref = ExtractedReference(label="Aktenzeichen", value="XYZ-1", line_ids=["p1-l2"])
    facts = verify(extraction(reference_numbers=[fake_ref]), DOC)
    assert facts.reference_numbers == []


def test_letter_date_hint_is_a_whole_word() -> None:
    # Regression: "den " inside "Studierenden" made a permission date look like the letter date.
    lines = [
        "Stadt Kleinhausen",
        "Seit dem 01.03.2024 ist es ausländischen Studierenden erlaubt, zu arbeiten.",
    ]
    doc = LetterDocument(lines=[OcrLine(page=1, index=i, text=t) for i, t in enumerate(lines, 1)])
    empty = extraction(letter_date=ExtractedDate(value=None, line_ids=[]), deadlines=[], amounts=[])
    assert verify(empty, doc).letter_date is None


def test_receipt_form_date_is_not_the_letter_date() -> None:
    lines = [
        "Stadt Kleinhausen",
        "Ihr Antrag wurde bewilligt.",
        "Empfangsbekenntnis",
        "Kleinhausen, den 04.05.2026",
    ]
    doc = LetterDocument(lines=[OcrLine(page=1, index=i, text=t) for i, t in enumerate(lines, 1)])
    empty = extraction(letter_date=ExtractedDate(value=None, line_ids=[]), deadlines=[], amounts=[])
    assert verify(empty, doc).letter_date is None


# --- Findings from real and sample letters (see docs/ai/evaluation.md, "Real letters") ---------

REAL = LetterDocument(
    lines=[
        OcrLine(page=1, index=i, text=t)
        for i, t in enumerate(
            [
                "Stadt Musterstadt - Bußgeldstelle",
                "Datum 08.02.2018",
                "Geldbuße  380, 00  EUR",
                "Festgesetzt werden  52.112,00  2.146,32",
                "über einen Gesamtbetrag in Höhe von  _EUR",
                "Bitte reichen Sie bis zum TT.MM.2015 den Mietvertrag ein.",
                "wenn Sie nicht innerhalb von zwei Wochen nach seiner Zustellung Einspruch einlegen.",
            ],
            1,
        )
    ]
)


def _amount(value: str, line: str) -> ExtractedAmount:
    return ExtractedAmount(value=value, currency="EUR", description="x", direction="to_pay", line_ids=[line])


def _deadline(day: str, line: str) -> ExtractedDeadline:
    return ExtractedDeadline(
        kind="explicit_date", date=day, relative_expression=None, description="x", line_ids=[line]
    )


def test_ocr_space_after_decimal_comma_and_table_amounts_are_verified() -> None:
    facts = verify(
        extraction(deadlines=[], amounts=[_amount("380.00", "p1-l3"), _amount("52112.00", "p1-l4")]), REAL
    )
    assert [a.status for a in facts.amounts] == [FactStatus.VERIFIED, FactStatus.VERIFIED]


def test_amount_from_a_blank_field_is_dropped() -> None:
    facts = verify(
        extraction(deadlines=[], amounts=[_amount("0.00", "p1-l5"), _amount("0.01", "p1-l5")]), REAL
    )
    assert facts.amounts == []


def test_placeholder_date_is_not_shown() -> None:
    facts = verify(
        extraction(
            amounts=[],
            deadlines=[_deadline("2015-11-01", "p1-l6")],
            letter_date=ExtractedDate(value="2015-11-01", line_ids=["p1-l6"]),
        ),
        REAL,
    )
    assert facts.deadlines[0].due_date is None
    assert facts.deadlines[0].note == NOTE_NO_DATE
    assert facts.letter_date == date(2018, 2, 8)  # the header date, not the invented one


def test_computed_date_is_replaced_by_the_documented_estimate() -> None:
    # The model added two weeks itself; the verifier recomputes it with the rule and says how.
    facts = verify(
        extraction(
            amounts=[],
            deadlines=[_deadline("2018-02-22", "p1-l7")],
            letter_date=ExtractedDate(value="2018-02-08", line_ids=["p1-l2"]),
        ),
        REAL,
    )
    d = facts.deadlines[0]
    assert d.is_estimate and d.rule and d.due_date is not None
    assert "envelope" in (d.note or "")  # formal delivery: the date on the envelope counts


def test_assessed_and_withheld_amounts_are_not_to_pay() -> None:
    doc = LetterDocument(
        lines=[
            OcrLine(page=1, index=i, text=x)
            for i, x in enumerate(
                [
                    "Finanzamt Lindenhagen",
                    "Datum: 15.06.2026",
                    "restgesetzt weraen..  6.418,00",
                    "ab Steuerabzug vom Lohn  5.977,00",
                    "demnach zu wenig gezahlt  441,00",
                ],
                1,
            )
        ]
    )
    amounts = [_amount("6418.00", "p1-l3"), _amount("5977.00", "p1-l4"), _amount("441.00", "p1-l5")]
    facts = verify(
        extraction(
            deadlines=[], amounts=amounts, letter_date=ExtractedDate(value="2026-06-15", line_ids=["p1-l2"])
        ),
        doc,
    )
    assert [a.direction for a in facts.amounts] == ["info", "info", "to_pay"]


OCR_TABLE = LetterDocument(
    lines=[
        OcrLine(page=1, index=1, text="Abfallgebührenbescheid 2024"),
        OcrLine(page=1, index=2, text="801 Restabfallbehälter 5 Leerungen 2,70 € 13.50 €"),
        OcrLine(page=1, index=3, text="Niederschlagswasserbeseitigung 0,27 115,83 €"),
        OcrLine(
            page=1,
            index=4,
            text="Ihr Erstattungsbetrag in Höhe von 479,96€ ist bis zum 4.November 2017 zu zahlen",
        ),
    ]
)


def test_misread_ocr_amounts_are_not_verified() -> None:
    # Held-out letters, 30 November 2026: the rules fallback proposed 50.00 and 27115.83 from these
    # lines and the verifier confirmed both. The real values are 13.50 and 115.83.
    amounts = [
        _amount("50.00", "p1-l2"),
        _amount("27115.83", "p1-l3"),
        _amount("13.50", "p1-l2"),
        _amount("115.83", "p1-l3"),
    ]
    facts = verify(extraction(deadlines=[], amounts=amounts), OCR_TABLE)
    assert [(a.value, a.status) for a in facts.amounts] == [
        (Decimal("13.50"), FactStatus.VERIFIED),
        (Decimal("115.83"), FactStatus.VERIFIED),
    ]


def test_deadline_without_space_after_the_day_is_verified() -> None:
    facts = verify(extraction(amounts=[], deadlines=[_deadline("2017-11-04", "p1-l4")]), OCR_TABLE)
    assert facts.deadlines[0].due_date == date(2017, 11, 4)
    assert facts.deadlines[0].status is FactStatus.VERIFIED


# --- "Verified" means the meaning is confirmed too (held-out letters, 30 November 2026) ---------

HEARING = LetterDocument(
    lines=[
        OcrLine(page=1, index=i, text=t)
        for i, t in enumerate(
            [
                "Jobcenter Musterstadt",
                "Datum: 02.07.2018",
                "Anhörung",
                "Gelegenheit, sich bis zum 20. Juli 2018 zum Sachverhalt zu äußern.",
                "Bewilligung (B) / Änderung (Ä) vom 06.09.2017 (B)",
                "Leistungsart: Bedarfe für Unterkunft und Heizung",
                "Betrag (bisher) Kind A) 143,72",
                "Betrag (neu) Kind A) 0,00",
                "Aufhebungssumme Kind A) 143,72",
                "Die Ordnungswidrigkeit kann mit einer Geldbuße bis zu 2.000 € geahndet werden.",
                "KG wurde in Höhe von (fast 3.700 Euro) überzahlt und ist zu erstatten.",
                "Der Widerspruch ist innerhalb eines Monats nach Bekanntgabe einzulegen.",
            ],
            1,
        )
    ]
)


def _hearing(**overrides: object) -> Extraction:
    base: dict[str, object] = {
        "amounts": [],
        "deadlines": [],
        "letter_date": ExtractedDate(value="2018-07-02", line_ids=["p1-l2"]),
    }
    return extraction(**(base | overrides))


def test_direction_is_shown_only_when_the_letter_says_so() -> None:
    # The model read the old benefit line as money to receive; nothing there says so.
    old = ExtractedAmount(
        value="143.72", currency="EUR", description="x", direction="to_receive", line_ids=["p1-l7"]
    )
    repay = _amount("143.72", "p1-l9")  # "Aufhebungssumme": the reader may have to pay this back
    facts = verify(_hearing(amounts=[old, repay]), HEARING)
    assert [(a.direction, a.status) for a in facts.amounts] == [
        ("info", FactStatus.VERIFIED),
        ("to_pay", FactStatus.VERIFIED),
    ]
    assert facts.amounts[0].note == NOTE_DIRECTION_UNCLEAR


def test_approximate_amount_and_limit_are_not_facts() -> None:
    facts = verify(_hearing(amounts=[_amount("3700.00", "p1-l11"), _amount("2000.00", "p1-l10")]), HEARING)
    approx, limit = facts.amounts
    assert approx.status is FactStatus.NEEDS_CHECK and approx.note == NOTE_APPROXIMATE
    assert limit.status is FactStatus.NEEDS_CHECK and limit.note == NOTE_LIMIT and limit.direction == "info"


def test_date_without_deadline_wording_is_not_a_verified_deadline() -> None:
    facts = verify(
        _hearing(deadlines=[_deadline("2018-07-20", "p1-l4"), _deadline("2017-09-06", "p1-l5")]), HEARING
    )
    reply, decision = facts.deadlines
    assert reply.status is FactStatus.VERIFIED
    assert decision.status is FactStatus.NEEDS_CHECK  # the date of an earlier decision


def test_earlier_decision_date_is_never_the_letter_date() -> None:
    no_date = LetterDocument(lines=[line for line in HEARING.lines if line.index != 2])
    facts = verify(_hearing(letter_date=ExtractedDate(value="2017-09-06", line_ids=["p1-l5"])), no_date)
    assert facts.letter_date is None


def test_no_estimate_from_an_unconfirmed_letter_date() -> None:
    relative = ExtractedDeadline(
        kind="relative",
        date=None,
        relative_expression="innerhalb eines Monats nach Bekanntgabe",
        description="Objection",
        line_ids=["p1-l12"],
    )
    confirmed = verify(_hearing(deadlines=[relative]), HEARING)
    assert confirmed.deadlines[0].due_date is not None
    guessed = verify(
        _hearing(deadlines=[relative], letter_date=ExtractedDate(value=None, line_ids=[])), HEARING
    )
    assert guessed.letter_date_status is FactStatus.NEEDS_CHECK  # found by the header fallback only
    assert guessed.deadlines[0].due_date is None
    assert guessed.deadlines[0].note == NOTE_LETTER_DATE_UNSURE


def test_period_start_is_never_the_letter_date() -> None:
    # Typed forum letter without a date: the model took the start of the period.
    doc = LetterDocument(
        lines=[
            OcrLine(page=1, index=1, text="Sehr geehrte Frau ..,"),
            OcrLine(page=1, index=2, text="Zeitraum: 01.10.2016] - 31.10.2016"),
            OcrLine(
                page=1,
                index=3,
                text="Ihr Erstattungsbetrag in Höhe von 479,96€ ist bis zum 4.November 2017 zu zahlen",
            ),
        ]
    )
    facts = verify(_hearing(letter_date=ExtractedDate(value="2016-10-01", line_ids=["p1-l2"])), doc)
    assert facts.letter_date is None
    iso = LetterDocument(lines=[OcrLine(page=1, index=1, text="Datum: 2026-03-10")])
    assert (
        verify(
            _hearing(letter_date=ExtractedDate(value="2026-03-10", line_ids=["p1-l1"])), iso
        ).letter_date_status
        is FactStatus.VERIFIED
    )


def test_law_date_is_not_the_letter_date_but_a_merged_header_row_is() -> None:
    doc = LetterDocument(
        lines=[
            OcrLine(page=1, index=1, text="STADT FRANKFURT AM MAIN DER MAGISTRAT"),
            OcrLine(page=1, index=2, text="612.412000  Frankfurt am Main,  03.06.2025"),
            OcrLine(
                page=1, index=3, text="dem Wohngeldgesetz (WoGG) vom 24. September 2008 (BGBl. I S. 1856)"
            ),
        ]
    )
    law = verify(_hearing(letter_date=ExtractedDate(value="2008-09-24", line_ids=["p1-l3"])), doc)
    assert law.letter_date == date(2025, 6, 3)  # the header row, found by the code, not the law
    assert law.letter_date_status is FactStatus.NEEDS_CHECK
    right = verify(_hearing(letter_date=ExtractedDate(value="2025-06-03", line_ids=["p1-l2"])), doc)
    assert right.letter_date_status is FactStatus.VERIFIED


def test_credit_with_minus_sign_is_never_to_pay() -> None:
    doc = LetterDocument(
        lines=[OcrLine(page=1, index=1, text="Gutschrift für 2023 fällig am 15.03.2024 -54,00 €")]
    )
    facts = verify(_hearing(amounts=[_amount("54.00", "p1-l1")]), doc)
    assert facts.amounts[0].direction == "info"
