"""Recognizers for individual cell values.

The profiler and the fixer both import these functions, so whatever the
profiler reports as a problem is exactly what the fixer can repair.

Every function here is a plain string -> value test. They are deliberately
conservative: if a value is ambiguous ("$1,2" outside the US convention,
"3/4" which could be March 4th or three quarters) we do not guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

NULL_TOKENS = frozenset({"", "na", "n/a", "nan", "null", "none", "nil", "-"})

TRUE_TOKENS = frozenset({"true", "t", "yes", "y", "1", "on"})
FALSE_TOKENS = frozenset({"false", "f", "no", "n", "0", "off"})
CANONICAL_BOOLEANS = frozenset({"true", "false"})
# Tokens that are both booleans and ordinary numbers. They convert inside a
# boolean column, but never decide that a column *is* one.
NUMERIC_BOOLEAN_TOKENS = frozenset({"1", "0"})

MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
MONTH_RE = "(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")(?![a-z])"

DMY_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
YEAR_FIRST_RE = re.compile(r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?:[ T].*)?$")
DAY_FIRST_RE = re.compile(r"^(\d{1,2})[ -](" + MONTH_RE + r")[ -](\d{4})$", re.IGNORECASE)
MONTH_FIRST_RE = re.compile(r"^(" + MONTH_RE + r")[ -](\d{1,2}),?[ -](\d{4})$", re.IGNORECASE)

# Currency markers we understand. Anything else stays untouched.
CURRENCY_SYMBOLS = "$\u20ac\u00a3\u00a5"
CURRENCY_WORDS = {
    "usd": "USD", "eur": "EUR", "gbp": "GBP", "jpy": "JPY", "₹": "INR", "inr": "INR",
}

CLEAN_INTEGER_RE = re.compile(r"^[+-]?\d+$")
CLEAN_FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)$")
THOUSANDS_RE = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
PERCENT_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?\s*%$")
CURRENCY_SYMBOL_RE = re.compile(r"^([" + re.escape(CURRENCY_SYMBOLS) + r"])\s*([+-]?\d[\d,]*(?:\.\d+)?)$")
CURRENCY_WORD_RE = re.compile(r"^([+-]?\d[\d,]*(?:\.\d+)?)\s*([A-Za-z₹]+)$")


@dataclass(frozen=True)
class NumericValue:
    """A numeric value found inside text, with its display formatting."""

    value: float
    kind: str  # "plain" | "thousands" | "currency" | "percent"
    prefix: str = ""  # e.g. "$" for currency
    suffix: str = ""  # e.g. " EUR" or "%"


def is_null(value: Any) -> bool:
    """True for empty cells and common textual stand-ins for empty."""
    if value is None:
        return True
    if isinstance(value, float) and value != value:  # NaN
        return True
    text = str(value).strip()
    return text.lower() in NULL_TOKENS


def is_canonical_boolean(text: str) -> bool:
    return text.strip().lower() in CANONICAL_BOOLEANS


def boolean_value(text: str) -> bool | None:
    """Map a Yes/No-style token to True/False, or None if it is not a boolean."""
    token = text.strip().lower()
    if token in TRUE_TOKENS:
        return True
    if token in FALSE_TOKENS:
        return False
    return None


def parse_number(text: str) -> NumericValue | None:
    """Parse a number that is stored as text, such as '1,200', '$45' or '12%'.

    Plain strings like '42' and '3.5' are also returned (kind='plain') so
    callers can decide whether they count as a problem in their column.
    """
    stripped = text.strip()
    if not stripped or stripped.lower() in NULL_TOKENS:
        return None
    if CLEAN_INTEGER_RE.match(stripped) or CLEAN_FLOAT_RE.match(stripped):
        return NumericValue(float(stripped), "plain")
    if THOUSANDS_RE.match(stripped):
        return NumericValue(float(stripped.replace(",", "")), "thousands")
    if PERCENT_RE.match(stripped):
        number = float(stripped.rstrip(" %"))
        return NumericValue(number, "percent", suffix="%")
    match = CURRENCY_SYMBOL_RE.match(stripped)
    if match:
        symbol, digits = match.groups()
        if THOUSANDS_RE.match(digits) or CLEAN_FLOAT_RE.match(digits):
            return NumericValue(float(digits.replace(",", "")), "currency", prefix=symbol)
    match = CURRENCY_WORD_RE.match(stripped)
    if match:
        digits, word = match.groups()
        code = CURRENCY_WORDS.get(word.lower())
        if code and (THOUSANDS_RE.match(digits) or CLEAN_FLOAT_RE.match(digits)):
            return NumericValue(float(digits.replace(",", "")), "currency", suffix=" " + code)
    return None


def _make_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def month_from_name(name: str) -> int | None:
    return MONTHS.get(name.lower().rstrip("."))


def parse_text_date(text: str) -> tuple[date, str] | None:
    """Parse a date written as text. Returns (date, style) or None.

    Styles: "iso" (2024-01-03), "dmy-slash" (03/01/2024, day first),
    "dmy-month-name" (3 Jan 2024), "month-name-first" (Jan 3 2024).
    "3/4/2024" is accepted as day-first, to match the tool's documented
    dd/mm/yyyy convention.
    """
    stripped = text.strip()
    if not stripped:
        return None

    match = DMY_RE.match(stripped)
    if match:
        day, month, year = (int(part) for part in match.groups())
        parsed = _make_date(year, month, day)
        return (parsed, "dmy-slash") if parsed else None

    match = YEAR_FIRST_RE.match(stripped)
    if match:
        year, month, day = (int(part) for part in match.groups())
        parsed = _make_date(year, month, day)
        return (parsed, "iso") if parsed else None

    match = DAY_FIRST_RE.match(stripped)
    if match:
        day_text, month_name, year_text = match.groups()
        parsed = _make_date(int(year_text), month_from_name(month_name) or 0, int(day_text))
        return (parsed, "dmy-month-name") if parsed else None

    match = MONTH_FIRST_RE.match(stripped)
    if match:
        month_name, day_text, year_text = match.groups()
        parsed = _make_date(int(year_text), month_from_name(month_name) or 0, int(day_text))
        return (parsed, "month-name-first") if parsed else None

    return None


def date_reject_reason(text: str) -> str | None:
    """Why ``text`` looks like a date but is not one under our convention.

    Returns the explanation for a slash date that fails DD/MM/YYYY, and None
    for anything else (not date-shaped, or a valid date). The convention is
    never widened here: we explain the rejection, we do not retry mm/dd/yyyy.
    """
    match = DMY_RE.match(str(text).strip())
    if not match:
        return None
    day, month, year = (int(part) for part in match.groups())
    if _make_date(year, month, day) is not None:
        return None
    if not 1 <= month <= 12:
        return f"Could not parse using DD/MM/YYYY. Month {month} is invalid."
    return f"Could not parse using DD/MM/YYYY. Day {day} is not valid in month {month}."


def is_date_like(value: Any) -> bool:
    """True for real date values or text that parses as a date."""
    if isinstance(value, (datetime, date)):
        return True
    return parse_text_date(str(value)) is not None


def to_iso_date(value: Any) -> str | None:
    """Convert a cell to YYYY-MM-DD, or None if it is not a date we understand."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    parsed = parse_text_date(str(value))
    return parsed[0].isoformat() if parsed else None
