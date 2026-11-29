"""Deterministic parsers for German dates and money amounts.

These parsers are the source of truth for the grounding check. The LLM
proposes a value and a source line. This module decides whether the line
really contains that value.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

MONTHS: dict[str, int] = {
    "januar": 1, "jänner": 1, "jan": 1,
    "februar": 2, "feb": 2,
    "märz": 3, "maerz": 3, "marz": 3, "mär": 3, "mrz": 3,
    "april": 4, "apr": 4,
    "mai": 5,
    "juni": 6, "jun": 6,
    "juli": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "oktober": 10, "okt": 10,
    "november": 11, "nov": 11,
    "dezember": 12, "dez": 12,
}  # fmt: skip

_MONTH_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))

# 15.12.2026 | 15.12.26 | 15. 12. 2026 | 5.1.2027
_NUMERIC_DATE = re.compile(r"(?<!\d)(\d{1,2})\s?\.\s?(\d{1,2})\s?\.\s?(\d{4}|\d{2})(?!\d)")
# 15. Dezember 2026 | 15 Dez. 2026 | 4.November 2017 (no space after the day)
_WORD_DATE = re.compile(rf"(?<!\d)(\d{{1,2}})(?:\.\s*|\s+)({_MONTH_ALT})\.?\s+(\d{{4}})(?!\d)", re.IGNORECASE)
# 2026-12-15
_ISO_DATE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")

# 1.234,56 € | 1234,56 EUR | EUR 1.234,56 | 12 € | 1 234,56 Euro
# OCR often prints the decimal comma as a dot: "13.50 €", "1.097.42 €". A dot followed by
# exactly two digits cannot be a German thousands separator, so it is read as the decimal mark.
_OCR_DOT_DECIMAL = r"\d{1,3}(?:\.\d{3})*\.\d{2}(?![\d,])"
_AMOUNT_NUMBER = rf"{_OCR_DOT_DECIMAL}|\d{{1,3}}(?:[.\s  ]\d{{3}})+(?:,\d{{1,2}})?|\d+(?:,\d{{1,2}})?"
_CURRENCY = r"(?:€|EUR|Euro)"
# A number never starts right after a digit, dot or comma. Otherwise "13.50 €" would yield
# 50.00, and two table cells "0,27 115,83 €" would fuse into 27 115,83.
_AMOUNT = re.compile(
    rf"(?:{_CURRENCY}\s?(?P<a>{_AMOUNT_NUMBER})(?:\s?€)?)"
    rf"|(?:(?<![\d.,])(?P<b>{_AMOUNT_NUMBER})\s?{_CURRENCY})",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    """Normalize Unicode, whitespace and common OCR quirks for matching."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace(" ", " ").replace(" ", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return _OCR_DECIMAL_SPACE.sub(r"\1,\2", text)


# OCR often reads "380,00 EUR" as "380, 00 EUR".
_OCR_DECIMAL_SPACE = re.compile(r"(\d),\s(\d{2})(?=\s?(?:€|EUR|Euro)\b)", re.IGNORECASE)
# A German money number without a currency marker, as in tax tables: 52.112,00 | 651,81
_BARE_MONEY = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3})*,\d{2}(?![\d,])(?!\s?%)")


def _two_digit_year(year: int) -> int:
    return 2000 + year if year < 70 else 1900 + year


def find_dates(text: str) -> list[date]:
    """Return every valid calendar date written in ``text``, in order of appearance."""
    text = normalize(text)
    found: list[tuple[int, date]] = []
    for match in _NUMERIC_DATE.finditer(text):
        day, month, year_s = int(match[1]), int(match[2]), match[3]
        year = int(year_s) if len(year_s) == 4 else _two_digit_year(int(year_s))
        _append_date(found, match.start(), year, month, day)
    for match in _WORD_DATE.finditer(text):
        month = MONTHS[match[2].lower()]
        _append_date(found, match.start(), int(match[3]), month, int(match[1]))
    for match in _ISO_DATE.finditer(text):
        _append_date(found, match.start(), int(match[1]), int(match[2]), int(match[3]))
    found.sort(key=lambda item: item[0])
    return [d for _, d in found]


def _append_date(found: list[tuple[int, date]], pos: int, y: int, m: int, d: int) -> None:
    try:
        found.append((pos, date(y, m, d)))
    except ValueError:
        return


def parse_amount(raw: str) -> Decimal | None:
    """Parse a German-formatted number such as ``1.234,56`` into a Decimal.

    An OCR form with a dot as the decimal mark (``13.50``, ``1.097.42``) is also accepted.
    """
    if "," not in raw and re.fullmatch(_OCR_DOT_DECIMAL, raw.strip()):
        head, cents = raw.strip().rsplit(".", 1)
        raw = f"{head},{cents}"
    cleaned = re.sub(r"[.\s  ]", "", raw).replace(",", ".")
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _amounts_with_spans(text: str) -> list[tuple[Decimal, tuple[int, int]]]:
    found: list[tuple[Decimal, tuple[int, int]]] = []
    for match in _AMOUNT.finditer(text):
        group = "a" if match.group("a") else "b"
        raw = match.group(group)
        value = parse_amount(raw) if raw else None
        if value is not None:
            found.append((value, match.span(group)))
    return found


def find_amounts(text: str) -> list[Decimal]:
    """Return every money amount with a currency marker in ``text``."""
    return [value for value, _ in _amounts_with_spans(normalize(text))]


def find_money_numbers(text: str) -> list[Decimal]:
    """Amounts with a currency marker, plus bare numbers in strict German money format.

    Tables in tax assessments put "EUR" only in the column head, so "52.112,00" stands alone.
    Two decimals after a comma are required, so dates, counts and percentages do not match.
    """
    text = normalize(text)
    with_spans = _amounts_with_spans(text)
    found = [value for value, _ in with_spans]
    for match in _BARE_MONEY.finditer(text):
        # "1 234,50 EUR" is one amount; its tail "234,50" is not a second one.
        if any(start < match.end() and match.start() < end for _, (start, end) in with_spans):
            continue
        value = parse_amount(match.group(0))
        if value is not None:
            found.append(value)
    return found


def parse_decimal_value(value: str) -> Decimal | None:
    """Parse an LLM-provided amount. Accepts ``1234.56`` and German ``1.234,56``."""
    value = value.strip().replace("€", "").replace("EUR", "").strip()
    if re.fullmatch(r"-?\d+(\.\d{1,2})?", value):
        return Decimal(value).quantize(Decimal("0.01"))
    return parse_amount(value)


def parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        dates = find_dates(value)
        return dates[0] if dates else None


# A word right before an amount that makes it inexact ("fast 3.700 Euro") or a limit rather than
# a sum ("Geldbuße bis zu 2.000 €", "Kosten von mindestens 30,00 Euro").
_APPROXIMATE = re.compile(r"\b(?:fast|ca\.?|circa|zirka|etwa|rund|ungefähr|knapp)\s*\(?\s*$", re.IGNORECASE)
_LIMIT = re.compile(
    r"\b(?:bis\s+zu|mindestens|höchstens|maximal|mehr\s+als|weniger\s+als)\s*\(?\s*$", re.IGNORECASE
)


def qualified_amounts(text: str) -> dict[Decimal, str]:
    """Amounts in ``text`` that the letter gives only approximately or as a limit.

    Returns ``{value: "approximate" | "limit"}``. An amount that also appears without such a word
    is not returned: then the letter states it exactly somewhere in ``text``.
    """
    text = normalize(text)
    qualified: dict[Decimal, str] = {}
    exact: set[Decimal] = set()
    for match in _AMOUNT.finditer(text):
        raw = match.group("a") or match.group("b")
        value = parse_amount(raw) if raw else None
        if value is None:
            continue
        before = text[max(0, match.start() - 25) : match.start()]
        if _LIMIT.search(before):
            qualified[value] = "limit"
        elif _APPROXIMATE.search(before):
            qualified[value] = "approximate"
        else:
            exact.add(value)
    return {v: kind for v, kind in qualified.items() if v not in exact}
