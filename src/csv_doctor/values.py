"""Recognizers for individual cell values.

The profiler and the fixer both import these functions, so whatever the
profiler reports as a problem is exactly what the fixer can repair.

Every function here is conservative: if a value is ambiguous (for example
``1.250`` without column-level or explicit locale evidence, or ``3/4`` which
could be March 4th or three quarters) we do not guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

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
HYPHEN_DATE_RE = re.compile(r"^(\d{1,2})-(\d{1,2})-(\d{4})$")
YEAR_FIRST_RE = re.compile(r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?:[ T]00:00(?::00(?:\.0+)?)?)?$")
DAY_FIRST_RE = re.compile(r"^(\d{1,2})[ -](" + MONTH_RE + r")[ -](\d{4})$", re.IGNORECASE)
MONTH_FIRST_RE = re.compile(r"^(" + MONTH_RE + r")[ -](\d{1,2}),?[ -](\d{4})$", re.IGNORECASE)

# Currency registry: token -> (canonical_code_or_symbol, is_ambiguous_symbol).
# Multi-character prefixes (US$, C$, A$) must be checked before "$".
CURRENCY_SYMBOLS: dict[str, tuple[str, bool]] = {
    "US$": ("USD", False),
    "CA$": ("CAD", False),
    "AU$": ("AUD", False),
    "C$": ("CAD", False),
    "A$": ("AUD", False),
    "$": ("$", True),
    "\u20b9": ("INR", False),  # ₹
    "\u20ac": ("EUR", False),  # €
    "\u00a3": ("GBP", False),  # £
    "\u00a5": ("\u00a5", True),  # ¥ (JPY or CNY)
}

CURRENCY_CODES: dict[str, tuple[str, bool]] = {
    "USD": ("USD", False),
    "INR": ("INR", False),
    "EUR": ("EUR", False),
    "GBP": ("GBP", False),
    "JPY": ("JPY", False),
    "CHF": ("CHF", False),
    "CAD": ("CAD", False),
    "AUD": ("AUD", False),
}

_ORDERED_SYMBOLS = sorted(CURRENCY_SYMBOLS, key=len, reverse=True)
_SYMBOL_PATTERN = "|".join(re.escape(sym) for sym in _ORDERED_SYMBOLS)
_CODE_PATTERN = "|".join(sorted(CURRENCY_CODES, key=len, reverse=True))
CURRENCY_TOKEN_RE = re.compile(rf"(?:{_SYMBOL_PATTERN}|(?:{_CODE_PATTERN}))", re.IGNORECASE)
_PREFIX_SYMBOL_RE = re.compile(rf"^({_SYMBOL_PATTERN})\s*(.+)$")
_PREFIX_CODE_RE = re.compile(rf"^({_CODE_PATTERN})(?:\s+|(?=[+-]?\d|\())(.+)$", re.IGNORECASE)
_SUFFIX_SYMBOL_RE = re.compile(rf"^(.+?)\s*({_SYMBOL_PATTERN})$")
_SUFFIX_CODE_RE = re.compile(rf"^(.+?)\s+({_CODE_PATTERN})$", re.IGNORECASE)

# Explicit locale definitions: locale_name -> (thousands_kind, decimal_sep)
LOCALE_CONVENTIONS: dict[str, tuple[str, str]] = {
    "en_us": ("comma", "."),
    "en_in": ("comma", "."),
    "en_gb": ("comma", "."),
    "de_ch": ("apostrophe", "."),
    "de_de": ("dot", ","),
    "fr_fr": ("space", ","),
    "es_es": ("dot", ","),
    "nl_nl": ("dot", ","),
}

CLEAN_INTEGER_RE = re.compile(r"^[+-]?\d+$")
CLEAN_FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)$")
PERCENT_RE = re.compile(r"^([+-]?\d+(?:\.\d+)?)\s*%$")

# Unsigned numeric body patterns (evaluated after sign/parentheses/currency stripping).
_PLAIN_INT_RE = re.compile(r"^\d+$")
_PLAIN_DOT_RE = re.compile(r"^(?:\d+\.\d*|\.\d+)$")
_AMBIGUOUS_DOT_3_RE = re.compile(r"^[1-9]\d{0,2}\.\d{3}$")
_PLAIN_COMMA_RE = re.compile(r"^\d+,\d+$")
_SINGLE_COMMA_3_RE = re.compile(r"^[1-9]\d{0,2},\d{3}$")
_WESTERN_COMMA_DOT_RE = re.compile(r"^\d{1,3}(?:,\d{3})+\.\d+$")
_WESTERN_MULTI_COMMA_RE = re.compile(r"^\d{1,3}(?:,\d{3}){2,}$")
_INDIAN_COMMA_RE = re.compile(r"^\d{1,2}(?:,\d{2})+,\d{3}(?:\.\d+)?$")
_EU_DOT_COMMA_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+,\d+$")
_EU_MULTI_DOT_RE = re.compile(r"^\d{1,3}(?:\.\d{3}){2,}$")
_SPACE_GROUPED_RE = re.compile(r"^\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:([.,])\d+)?$")
_APOS_GROUPED_RE = re.compile(r"^\d{1,3}(?:['\u2019]\d{3})+(?:([.,])\d+)?$")


@dataclass(frozen=True)
class NumericValue:
    """A numeric value found inside text, with its display formatting."""

    value: float
    kind: str  # "plain" | "thousands" | "currency" | "percent"
    prefix: str = ""  # e.g. "$" or "INR "
    suffix: str = ""  # e.g. " EUR" or "%"
    currency: str | None = None
    currency_ambiguous: bool = False
    decimal_value: Decimal | None = None
    locale_style: str | None = None


@dataclass(frozen=True)
class NumberAnalysis:
    """Result of analyzing a cell under a column or explicit locale convention."""

    status: str  # "empty" | "parsed" | "ambiguous" | "not_numeric"
    number: NumericValue | None = None
    reason: str | None = None


def normalize_locale_name(locale: str | None) -> str | None:
    """Normalize a locale string like 'de-DE' or 'en_IN' to 'de_de' / 'en_in'."""
    if locale is None or locale == "auto":
        return None
    cleaned = locale.strip().lower().replace("-", "_")
    if not cleaned or cleaned == "auto":
        return None
    if cleaned not in LOCALE_CONVENTIONS:
        supported = ", ".join(sorted(LOCALE_CONVENTIONS))
        raise ValueError(f"Unsupported locale '{locale}'. Supported locales: auto, {supported}")
    return cleaned


def is_null(value: Any) -> bool:
    """True for empty cells and common textual stand-ins for empty."""
    if isinstance(value, str):
        stripped = value.strip()
        return not stripped or stripped.lower() in NULL_TOKENS
    if value is None:
        return True
    if isinstance(value, float) and value != value:  # NaN
        return True
    text = str(value).strip()
    return not text or text.lower() in NULL_TOKENS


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


def _lookup_currency(token: str) -> tuple[str, bool] | None:
    if token in CURRENCY_SYMBOLS:
        return CURRENCY_SYMBOLS[token]
    return CURRENCY_CODES.get(token.upper())


def _extract_currency_and_sign(stripped: str) -> tuple[str, int, str, str, str | None, bool] | None:
    """Extract (body, sign, prefix, suffix, currency, currency_ambiguous).

    Returns None if the string is not a valid numeric/currency shape.
    """
    if not stripped:
        return None

    sign = 1
    work = stripped
    # Outer accounting parentheses: "($1,200.50)", "(1.250,50 €)", "(1,250.50)"
    if work.startswith("(") and work.endswith(")"):
        inner = work[1:-1].strip()
        if not inner or inner[0] in "+-":
            return None
        sign = -1
        work = inner
    elif work[0] in "+-":
        sign = -1 if work[0] == "-" else 1
        work = work[1:].strip()
        if not work or work.startswith("("):
            return None

    prefix = ""
    suffix = ""
    currency: str | None = None
    currency_ambiguous = False

    # Check prefix currency token (symbol or 3-letter code).
    prefix_match = _PREFIX_SYMBOL_RE.match(work)
    if prefix_match:
        tok, rest = prefix_match.groups()
        info = _lookup_currency(tok)
        if info:
            currency, currency_ambiguous = info
            prefix = tok
            work = rest.strip()
    else:
        code_prefix_match = _PREFIX_CODE_RE.match(work)
        if code_prefix_match:
            tok, rest = code_prefix_match.groups()
            info = _lookup_currency(tok)
            if info:
                currency, currency_ambiguous = info
                prefix = tok.upper() + " "
                work = rest.strip()

    # Check suffix currency token (only if no prefix currency was already found).
    if currency is None:
        suffix_match = _SUFFIX_SYMBOL_RE.match(work)
        if suffix_match:
            rest, tok = suffix_match.groups()
            info = _lookup_currency(tok)
            if info:
                currency, currency_ambiguous = info
                suffix = tok
                work = rest.strip()
        else:
            code_suffix_match = _SUFFIX_CODE_RE.match(work)
            if code_suffix_match:
                rest, tok = code_suffix_match.groups()
                info = _lookup_currency(tok)
                if info:
                    currency, currency_ambiguous = info
                    suffix = " " + tok.upper()
                    work = rest.strip()

    if not work:
        return None

    # Handle inner accounting parentheses or inner sign after prefix currency:
    # e.g. "$(1,200.50)", "$-1,200", "USD -50.00".
    if work.startswith("(") and work.endswith(")"):
        if sign == -1:
            return None  # disallow double negative like "-($100)" or "(($100))"
        inner = work[1:-1].strip()
        if not inner or inner[0] in "+-":
            return None
        sign = -1
        work = inner
    elif work[0] in "+-":
        if sign == -1 and stripped[0] == "-":
            return None  # disallow "--100"
        if stripped.startswith("("):
            return None  # disallow "($-100)"
        sign = -1 if work[0] == "-" else 1
        work = work[1:].strip()

    if not work or work[0] in "+-()":
        return None
    # Reject leftover currency tokens or stray letters.
    if any(ch.isalpha() for ch in work):
        return None

    return work, sign, prefix, suffix, currency, currency_ambiguous


def _parse_body_with_convention(
    body: str,
    convention: str,
    explicit_locale: str | None,
) -> tuple[Decimal | None, str | None, str | None, str | None]:
    """Parse an unsigned numeric body into (Decimal, kind, locale_style, ambiguous_reason).

    ``convention`` is one of: ``"dot_decimal"``, ``"comma_decimal"``,
    ``"conflict"``, ``"unknown"``, or ``"standalone"``.
    """
    if _PLAIN_INT_RE.match(body):
        return Decimal(body), "plain", "plain", None

    # Unambiguous multi-separator formats first:
    if _INDIAN_COMMA_RE.match(body):
        if explicit_locale and LOCALE_CONVENTIONS[explicit_locale][1] == ",":
            return None, None, None, f"Indian grouping '{body}' conflicts with locale '{explicit_locale}'"
        return Decimal(body.replace(",", "")), "thousands", "indian", None

    if _WESTERN_COMMA_DOT_RE.match(body):
        if explicit_locale and LOCALE_CONVENTIONS[explicit_locale][1] == ",":
            return None, None, None, f"dot-decimal '{body}' conflicts with locale '{explicit_locale}'"
        return Decimal(body.replace(",", "")), "thousands", "dot-decimal", None

    if _WESTERN_MULTI_COMMA_RE.match(body):
        if explicit_locale and LOCALE_CONVENTIONS[explicit_locale][1] == ",":
            return None, None, None, f"comma-thousands '{body}' conflicts with locale '{explicit_locale}'"
        if convention == "comma_decimal":
            return None, None, None, f"comma-thousands '{body}' conflicts with comma-decimal column"
        return Decimal(body.replace(",", "")), "thousands", "dot-decimal", None

    if _EU_DOT_COMMA_RE.match(body):
        if explicit_locale and LOCALE_CONVENTIONS[explicit_locale][1] == ".":
            return None, None, None, f"comma-decimal '{body}' conflicts with locale '{explicit_locale}'"
        return Decimal(body.replace(".", "").replace(",", ".")), "thousands", "comma-decimal", None

    if _EU_MULTI_DOT_RE.match(body):
        if explicit_locale and LOCALE_CONVENTIONS[explicit_locale][1] == ".":
            return None, None, None, f"dot-thousands '{body}' conflicts with locale '{explicit_locale}'"
        if convention == "dot_decimal":
            return None, None, None, f"dot-thousands '{body}' conflicts with dot-decimal column"
        return Decimal(body.replace(".", "")), "thousands", "comma-decimal", None

    space_match = _SPACE_GROUPED_RE.match(body)
    if space_match:
        dec_sep = space_match.group(1)
        cleaned = body.replace(" ", "").replace("\u00a0", "").replace("\u202f", "")
        if dec_sep == ",":
            if explicit_locale and LOCALE_CONVENTIONS[explicit_locale][1] == ".":
                return None, None, None, f"comma-decimal '{body}' conflicts with locale '{explicit_locale}'"
            cleaned = cleaned.replace(",", ".")
            style = "space-comma"
        else:
            if explicit_locale and LOCALE_CONVENTIONS[explicit_locale][1] == ",":
                return None, None, None, f"dot-decimal '{body}' conflicts with locale '{explicit_locale}'"
            style = "space-dot" if dec_sep == "." else "space"
        return Decimal(cleaned), "thousands", style, None

    apos_match = _APOS_GROUPED_RE.match(body)
    if apos_match:
        dec_sep = apos_match.group(1)
        cleaned = body.replace("'", "").replace("\u2019", "")
        if dec_sep == ",":
            if explicit_locale and LOCALE_CONVENTIONS[explicit_locale][1] == ".":
                return None, None, None, f"comma-decimal '{body}' conflicts with locale '{explicit_locale}'"
            cleaned = cleaned.replace(",", ".")
            style = "apostrophe-comma"
        else:
            if explicit_locale and LOCALE_CONVENTIONS[explicit_locale][1] == ",":
                return None, None, None, f"dot-decimal '{body}' conflicts with locale '{explicit_locale}'"
            style = "apostrophe-dot"
        return Decimal(cleaned), "thousands", style, None

    # Single-separator dot formats: e.g. "450.00" or "1.250"
    if _PLAIN_DOT_RE.match(body):
        if _AMBIGUOUS_DOT_3_RE.match(body):
            if explicit_locale:
                dec = LOCALE_CONVENTIONS[explicit_locale][1]
                if dec == ",":
                    return Decimal(body.replace(".", "")), "thousands", "comma-decimal", None
                return Decimal(body), "plain", "dot-decimal", None
            if convention == "comma_decimal":
                return Decimal(body.replace(".", "")), "thousands", "comma-decimal", None
            if convention == "dot_decimal":
                return Decimal(body), "plain", "dot-decimal", None
            if convention == "standalone":
                return None, None, None, f"ambiguous separator in '{body}' (could be 1.25 or 1250)"
            return None, None, None, f"ambiguous separator in '{body}' without locale or column evidence"

        # Non-3-digit dot decimal (e.g. "450.00", ".5", "0.125")
        if explicit_locale and LOCALE_CONVENTIONS[explicit_locale][1] == ",":
            return None, None, None, f"dot-decimal '{body}' conflicts with locale '{explicit_locale}'"
        if convention == "comma_decimal":
            return None, None, None, f"dot-decimal '{body}' conflicts with comma-decimal column"
        return Decimal(body), "plain", "dot-decimal", None

    # Single-separator comma formats: e.g. "1,250" or "1250,50"
    if _PLAIN_COMMA_RE.match(body):
        if _SINGLE_COMMA_3_RE.match(body):
            if explicit_locale:
                dec = LOCALE_CONVENTIONS[explicit_locale][1]
                if dec == ",":
                    return Decimal(body.replace(",", ".")), "plain", "comma-decimal", None
                return Decimal(body.replace(",", "")), "thousands", "dot-decimal", None
            if convention == "comma_decimal":
                return Decimal(body.replace(",", ".")), "plain", "comma-decimal", None
            if convention in ("dot_decimal", "standalone", "unknown"):
                return Decimal(body.replace(",", "")), "thousands", "dot-decimal", None
            return None, None, None, f"ambiguous separator in '{body}' due to conflicting column formats"

        # Non-3-digit comma decimal (e.g. "1250,50", "12,5"):
        if explicit_locale and LOCALE_CONVENTIONS[explicit_locale][1] == ".":
            return None, None, None, f"comma-decimal '{body}' conflicts with locale '{explicit_locale}'"
        if convention == "dot_decimal":
            return None, None, None, f"comma-decimal '{body}' conflicts with dot-decimal column"
        if convention in ("unknown", "conflict"):
            return None, None, None, f"ambiguous comma-decimal '{body}' without locale or column evidence"
        return Decimal(body.replace(",", ".")), "thousands", "comma-decimal", None

    return None, None, None, None


def _classify_body_signal(body: str) -> str | None:
    """Return 'dot', 'comma', or None for a single extracted numeric body."""
    if (
        _INDIAN_COMMA_RE.match(body)
        or _WESTERN_COMMA_DOT_RE.match(body)
        or _WESTERN_MULTI_COMMA_RE.match(body)
        or (_PLAIN_DOT_RE.match(body) and not _AMBIGUOUS_DOT_3_RE.match(body))
    ):
        return "dot"
    if (
        _EU_DOT_COMMA_RE.match(body)
        or _EU_MULTI_DOT_RE.match(body)
        or (_PLAIN_COMMA_RE.match(body) and not _SINGLE_COMMA_3_RE.match(body))
    ):
        return "comma"
    space_match = _SPACE_GROUPED_RE.match(body)
    if space_match:
        if space_match.group(1) == ",":
            return "comma"
        if space_match.group(1) == ".":
            return "dot"
    apos_match = _APOS_GROUPED_RE.match(body)
    if apos_match:
        if apos_match.group(1) == ",":
            return "comma"
        if apos_match.group(1) == ".":
            return "dot"
    return None


def infer_column_number_convention(raw_values: Iterable[Any], locale: str | None = None) -> str:
    """Infer a column's separator convention from unambiguous cells.

    Returns one of: ``"dot_decimal"``, ``"comma_decimal"``, ``"conflict"``,
    or ``"unknown"``. If ``locale`` is provided (not ``"auto"``), returns the
    locale's convention directly.
    """
    normalized_locale = normalize_locale_name(locale)
    if normalized_locale is not None:
        return "comma_decimal" if LOCALE_CONVENTIONS[normalized_locale][1] == "," else "dot_decimal"

    dot_signals = 0
    comma_signals = 0
    for raw in raw_values:
        if is_null(raw):
            continue
        text = raw.strip() if isinstance(raw, str) else str(raw).strip()
        if not text or (text.isascii() and text.isdigit()) or PERCENT_RE.match(text):
            continue
        extracted = _extract_currency_and_sign(text)
        if extracted is None:
            continue
        signal = _classify_body_signal(extracted[0])
        if signal == "dot":
            dot_signals += 1
        elif signal == "comma":
            comma_signals += 1

    if dot_signals and comma_signals:
        return "conflict"
    if dot_signals:
        return "dot_decimal"
    if comma_signals:
        return "comma_decimal"
    return "unknown"


MAX_COLUMN_CACHE = 50_000


def summarize_column_numbers(
    non_empty: Iterable[str],
    locale: str | None = None,
    max_examples: int = 5,
) -> tuple[int, list[str], list[str], dict[str, int]]:
    """Single-pass column number analysis with bounded caching.

    Returns ``(formatted_count, formatted_examples, ambiguous_details, currency_counts)``.
    """
    normalized_locale = normalize_locale_name(locale)
    explicit_convention = (
        ("comma_decimal" if LOCALE_CONVENTIONS[normalized_locale][1] == "," else "dot_decimal")
        if normalized_locale is not None
        else None
    )

    # First pass over unique non-integer strings (bounded cache) to infer convention
    # without re-running _extract_currency_and_sign in the second pass.
    extracted_cache: dict[str, tuple[str, int, str, str, str | None, bool] | None] = {}
    dot_signals = 0
    comma_signals = 0
    stripped_values: list[str] = []

    for raw in non_empty:
        stripped = raw.strip() if isinstance(raw, str) else str(raw).strip()
        stripped_values.append(stripped)
        if explicit_convention is not None:
            continue
        if not stripped or (stripped.isascii() and stripped.isdigit()) or PERCENT_RE.match(stripped):
            continue
        if stripped in extracted_cache:
            extracted = extracted_cache[stripped]
        else:
            extracted = _extract_currency_and_sign(stripped)
            if len(extracted_cache) < MAX_COLUMN_CACHE:
                extracted_cache[stripped] = extracted
        if extracted is not None:
            signal = _classify_body_signal(extracted[0])
            if signal == "dot":
                dot_signals += 1
            elif signal == "comma":
                comma_signals += 1

    if explicit_convention is not None:
        convention = explicit_convention
    elif dot_signals and comma_signals:
        convention = "conflict"
    elif dot_signals:
        convention = "dot_decimal"
    elif comma_signals:
        convention = "comma_decimal"
    else:
        convention = "unknown"

    analysis_cache: dict[tuple[str, str, str | None], NumberAnalysis] = {}
    formatted_count = 0
    formatted_examples: list[str] = []
    ambiguous: list[str] = []
    ambiguous_seen: set[str] = set()
    currencies: dict[str, int] = {}

    for stripped in stripped_values:
        if not stripped or stripped.lower() in NULL_TOKENS:
            continue
        if stripped.isascii() and stripped.isdigit():
            continue  # plain integer: never formatted, never ambiguous, no currency

        cache_key = (stripped, convention, normalized_locale)
        cached = analysis_cache.get(cache_key)
        if cached is None:
            percent_match = PERCENT_RE.match(stripped)
            if percent_match:
                try:
                    dec = Decimal(percent_match.group(1))
                    cached = NumberAnalysis(
                        status="parsed",
                        number=NumericValue(
                            value=float(dec),
                            kind="percent",
                            suffix="%",
                            decimal_value=dec,
                            locale_style="plain",
                        ),
                    )
                except InvalidOperation:
                    cached = NumberAnalysis(status="not_numeric")
            else:
                extracted = (
                    extracted_cache[stripped]
                    if stripped in extracted_cache
                    else _extract_currency_and_sign(stripped)
                )
                if extracted is None:
                    cached = NumberAnalysis(status="not_numeric")
                else:
                    body, sign, prefix, suffix, currency, currency_ambiguous = extracted
                    dec, body_kind, locale_style, reason = _parse_body_with_convention(
                        body, convention, normalized_locale
                    )
                    if reason is not None:
                        cached = NumberAnalysis(status="ambiguous", reason=reason)
                    elif dec is None or body_kind is None:
                        cached = NumberAnalysis(status="not_numeric")
                    else:
                        signed_dec = dec if sign == 1 else -dec
                        kind = "currency" if currency is not None else body_kind
                        cached = NumberAnalysis(
                            status="parsed",
                            number=NumericValue(
                                value=float(signed_dec),
                                kind=kind,
                                prefix=prefix,
                                suffix=suffix,
                                currency=currency,
                                currency_ambiguous=currency_ambiguous,
                                decimal_value=signed_dec,
                                locale_style=locale_style,
                            ),
                        )
            if len(analysis_cache) < MAX_COLUMN_CACHE:
                analysis_cache[cache_key] = cached

        if cached.status == "parsed" and cached.number is not None:
            if cached.number.kind != "plain":
                formatted_count += 1
                if len(formatted_examples) < max_examples:
                    formatted_examples.append(stripped)
            if cached.number.currency is not None:
                currencies[cached.number.currency] = currencies.get(cached.number.currency, 0) + 1
        elif cached.status == "ambiguous":
            detail = f"{stripped}: {cached.reason}" if cached.reason else stripped
            if detail not in ambiguous_seen:
                ambiguous_seen.add(detail)
                ambiguous.append(detail)

    return formatted_count, formatted_examples, ambiguous, currencies


def analyze_number(
    text: str,
    convention: str = "standalone",
    locale: str | None = None,
) -> NumberAnalysis:
    """Analyze a cell value under a column convention or explicit locale."""
    normalized_locale = normalize_locale_name(locale)
    if normalized_locale is not None:
        convention = "comma_decimal" if LOCALE_CONVENTIONS[normalized_locale][1] == "," else "dot_decimal"

    stripped = text.strip() if isinstance(text, str) else str(text).strip()
    if not stripped or stripped.lower() in NULL_TOKENS:
        return NumberAnalysis(status="empty")

    if stripped.isascii() and stripped.isdigit():
        dec = Decimal(stripped)
        return NumberAnalysis(
            status="parsed",
            number=NumericValue(
                value=float(dec),
                kind="plain",
                decimal_value=dec,
                locale_style="plain",
            ),
        )

    percent_match = PERCENT_RE.match(stripped)
    if percent_match:
        try:
            dec = Decimal(percent_match.group(1))
        except InvalidOperation:
            return NumberAnalysis(status="not_numeric")
        return NumberAnalysis(
            status="parsed",
            number=NumericValue(
                value=float(dec),
                kind="percent",
                suffix="%",
                decimal_value=dec,
                locale_style="plain",
            ),
        )

    extracted = _extract_currency_and_sign(stripped)
    if extracted is None:
        return NumberAnalysis(status="not_numeric")
    body, sign, prefix, suffix, currency, currency_ambiguous = extracted

    dec, body_kind, locale_style, reason = _parse_body_with_convention(body, convention, normalized_locale)
    if reason is not None:
        return NumberAnalysis(status="ambiguous", reason=reason)
    if dec is None or body_kind is None:
        return NumberAnalysis(status="not_numeric")

    signed_dec = dec if sign == 1 else -dec
    kind = "currency" if currency is not None else body_kind
    return NumberAnalysis(
        status="parsed",
        number=NumericValue(
            value=float(signed_dec),
            kind=kind,
            prefix=prefix,
            suffix=suffix,
            currency=currency,
            currency_ambiguous=currency_ambiguous,
            decimal_value=signed_dec,
            locale_style=locale_style,
        ),
    )


def parse_number(text: str, locale: str | None = None) -> NumericValue | None:
    """Parse a number that is stored as text, such as '1,200', '$45', '₹1,25,000' or '12%'.

    Plain strings like '42' and '3.5' are also returned (kind='plain') so
    callers can decide whether they count as a problem in their column.
    Ambiguous values without an explicit locale return None.
    """
    result = analyze_number(text, convention="standalone", locale=locale)
    return result.number if result.status == "parsed" else None


def to_python_number(number: NumericValue) -> int | float | Decimal:
    """Convert a NumericValue (including percent scaling) to int, float, or exact Decimal."""
    dec = number.decimal_value if number.decimal_value is not None else Decimal(str(number.value))
    if number.kind == "percent":
        dec = dec / Decimal(100)
    if dec == dec.to_integral_value():
        return int(dec)
    as_float = float(dec)
    try:
        if Decimal(str(as_float)) == dec:
            return as_float
    except InvalidOperation:
        pass
    return dec


def _make_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def month_from_name(name: str) -> int | None:
    return MONTHS.get(name.lower().rstrip("."))


def infer_hyphen_date_order(raw_values: Iterable[Any]) -> str:
    """Infer column-level day/month order for ``NN-NN-YYYY`` hyphenated dates.

    Returns ``"dmy"``, ``"mdy"``, ``"conflict"``, or ``"unknown"``.
    """
    dmy_signals = 0
    mdy_signals = 0
    seen: set[str] = set()

    for raw in raw_values:
        if raw is None or (isinstance(raw, float) and raw != raw):
            continue
        text = raw.strip() if isinstance(raw, str) else str(raw).strip()
        if not (8 <= len(text) <= 10) or "-" not in text or not text[0].isdigit():
            continue
        if text in seen:
            continue
        if len(seen) < MAX_COLUMN_CACHE:
            seen.add(text)
        match = HYPHEN_DATE_RE.match(text)
        if not match:
            continue
        first, second, _ = (int(part) for part in match.groups())
        if first > 12 and 1 <= second <= 12:
            dmy_signals += 1
        elif second > 12 and 1 <= first <= 12:
            mdy_signals += 1

    if dmy_signals and mdy_signals:
        return "conflict"
    if dmy_signals:
        return "dmy"
    if mdy_signals:
        return "mdy"
    return "unknown"


def parse_text_date(text: str, hyphen_order: str = "standalone") -> tuple[date, str] | None:
    """Parse a date written as text. Returns (date, style) or None.

    Styles: "iso" (2024-01-03), "dmy-slash" (03/01/2024, day first),
    "dmy-hyphen" (03-01-2024 with column DMY evidence), "mdy-hyphen"
    (01-03-2024 with column MDY evidence), "dmy-month-name" (3 Jan 2024),
    "month-name-first" (Jan 3 2024).
    "3/4/2024" is accepted as day-first, to match the tool's documented
    dd/mm/yyyy convention. Ambiguous hyphenated dates without column
    evidence are never guessed.
    """
    stripped = text.strip()
    if len(stripped) < 6:
        return None

    match = DMY_RE.match(stripped)
    if match:
        day, month, year = (int(part) for part in match.groups())
        parsed = _make_date(year, month, day)
        return (parsed, "dmy-slash") if parsed else None

    if hyphen_order in ("dmy", "mdy"):
        match = HYPHEN_DATE_RE.match(stripped)
        if match:
            first, second, year = (int(part) for part in match.groups())
            if hyphen_order == "dmy":
                parsed = _make_date(year, second, first)
                return (parsed, "dmy-hyphen") if parsed else None
            parsed = _make_date(year, first, second)
            return (parsed, "mdy-hyphen") if parsed else None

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


def date_reject_reason(text: str, hyphen_order: str = "standalone") -> str | None:
    """Why ``text`` looks like a date but is not one under our convention.

    Returns the explanation for a slash date that fails DD/MM/YYYY, or for
    a hyphenated ``NN-NN-YYYY`` date that is invalid or ambiguous under
    ``hyphen_order``, and None for anything else.
    """
    stripped = str(text).strip()
    match = DMY_RE.match(stripped)
    if match:
        day, month, year = (int(part) for part in match.groups())
        if _make_date(year, month, day) is not None:
            return None
        if not 1 <= month <= 12:
            return f"Could not parse using DD/MM/YYYY. Month {month} is invalid."
        return f"Could not parse using DD/MM/YYYY. Day {day} is not valid in month {month}."

    if hyphen_order != "standalone":
        hmatch = HYPHEN_DATE_RE.match(stripped)
        if hmatch:
            first, second, year = (int(part) for part in hmatch.groups())
            if hyphen_order == "conflict":
                return "Ambiguous hyphenated date due to conflicting DD-MM-YYYY and MM-DD-YYYY values in column."
            if hyphen_order == "unknown":
                return "Ambiguous hyphenated date (could be DD-MM-YYYY or MM-DD-YYYY) without column evidence."
            if hyphen_order == "dmy":
                if _make_date(year, second, first) is not None:
                    return None
                if not 1 <= second <= 12:
                    return f"Could not parse using DD-MM-YYYY. Month {second} is invalid."
                return f"Could not parse using DD-MM-YYYY. Day {first} is not valid in month {second}."
            if hyphen_order == "mdy":
                if _make_date(year, first, second) is not None:
                    return None
                if not 1 <= first <= 12:
                    return f"Could not parse using MM-DD-YYYY. Month {first} is invalid."
                return f"Could not parse using MM-DD-YYYY. Day {second} is not valid in month {first}."

    return None


def is_date_like(value: Any, hyphen_order: str = "standalone") -> bool:
    """True for real date values or text that parses as a date."""
    if isinstance(value, (datetime, date)):
        return True
    return parse_text_date(str(value), hyphen_order=hyphen_order) is not None


def to_iso_date(value: Any, hyphen_order: str = "standalone") -> str | None:
    """Convert a cell to YYYY-MM-DD, or None if it is not a date we understand."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    parsed = parse_text_date(str(value), hyphen_order=hyphen_order)
    return parsed[0].isoformat() if parsed else None
