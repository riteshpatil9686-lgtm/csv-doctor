"""Inspect every column and row of a DataFrame and report what is wrong.

The profiler never changes data. It returns a Profile object that the
terminal report, the HTML report and the fixer all read from.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from . import values

MAX_EXAMPLES = 5
_CELL_INT_RE = re.compile(r"^[+-]?\d+$")
_CELL_FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+)$")


@dataclass
class Issue:
    """One problem found in the file."""

    code: str
    severity: str  # "info" or "warning"
    message: str
    column: str | None = None
    count: int = 0
    examples: list[str] = field(default_factory=list)
    fixable: bool = False


@dataclass
class ColumnProfile:
    """What one column looks like."""

    name: str
    inferred_type: str  # int, float, date, boolean, string, mixed, empty
    missing: int
    values_seen: int
    types_seen: dict[str, int]  # e.g. {"int": 12, "string": 2}

    @property
    def missing_percent(self) -> float:
        total = self.values_seen + self.missing
        return 0.0 if total == 0 else 100 * self.missing / total


@dataclass
class Profile:
    """Everything the tool learned about one file."""

    path: str
    rows: int
    columns: int
    header: list[str]
    row_numbers: list[int]  # spreadsheet line number of each row (header = 1)
    column_profiles: list[ColumnProfile]
    issues: list[Issue]
    duplicate_rows: int
    duplicate_positions: list[int]  # positional index of each duplicate row
    empty_rows: int
    empty_columns: list[str]
    missing_total: int
    extra_sheets: list[str] = field(default_factory=list)

    @property
    def issue_count(self) -> int:
        return len(self.issues)

    @property
    def warning_count(self) -> int:
        return sum(1 for issue in self.issues if issue.severity == "warning")


def cell_type(value: Any, hyphen_order: str = "standalone") -> str:
    """Classify a single non-empty cell value."""
    text = value.strip() if isinstance(value, str) else str(value).strip()
    if not text:
        return "empty"
    if values.boolean_value(text) is not None and text not in values.NUMERIC_BOOLEAN_TOKENS:
        return "boolean"
    if _CELL_INT_RE.match(text):
        return "int"
    if _CELL_FLOAT_RE.match(text):
        return "float"
    if len(text) >= 6 and values.parse_text_date(text, hyphen_order=hyphen_order) is not None:
        return "date"
    return "string"


def _column_stripped_and_null(column: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Return (stripped_str_series, is_null_bool_series) matching values.is_null."""
    stripped = column.fillna("").astype(str).str.strip()
    is_null_mask = stripped.str.lower().isin(values.NULL_TOKENS)
    return stripped, is_null_mask


def profile_frame(frame: pd.DataFrame, loaded: Any, locale: str = "auto") -> Profile:
    """Run every check on a loaded frame and collect the results."""
    header = list(frame.columns)
    raw_header = list(loaded.raw_header)

    stripped_cols: dict[str, pd.Series] = {}
    null_cols: dict[str, pd.Series] = {}
    empty_columns: list[str] = []
    for name in header:
        stripped_col, null_col = _column_stripped_and_null(frame[name])
        stripped_cols[name] = stripped_col
        null_cols[name] = null_col
        if bool(null_col.all()):
            empty_columns.append(name)

    non_empty_cols = [name for name in header if name not in empty_columns]
    if not non_empty_cols or frame.empty:
        blank_mask = pd.Series([], dtype=bool)
        duplicate_mask = pd.Series([], dtype=bool)
        duplicate_examples: list[str] = []
    else:
        not_all_na = ~frame[non_empty_cols].isna().all(axis=1)
        blank_mask = null_cols[non_empty_cols[0]][not_all_na]
        for name in non_empty_cols[1:]:
            blank_mask = blank_mask & null_cols[name][not_all_na]
        normalized = pd.DataFrame({name: stripped_cols[name][not_all_na] for name in non_empty_cols})
        duplicate_mask = normalized.duplicated(keep="first") & ~blank_mask
        dup_positions_all = [pos for pos, flag in enumerate(duplicate_mask.tolist()) if flag]
        if dup_positions_all:
            sampled = normalized.iloc[dup_positions_all[:MAX_EXAMPLES]]
            duplicate_examples = [" | ".join(row) for row in sampled.values.tolist()]
        else:
            duplicate_examples = []

    duplicate_count = int(duplicate_mask.sum()) if len(duplicate_mask) else 0
    duplicate_issue = (
        [Issue(
            code="duplicate_rows", severity="warning",
            message=f"{duplicate_count} row(s) are exact duplicates of an earlier row",
            count=duplicate_count, examples=duplicate_examples, fixable=True,
        )]
        if duplicate_count
        else []
    )

    sheet_names = list(getattr(loaded, "sheet_names", []))
    extra_sheets = sheet_names[1:] if len(sheet_names) > 1 else []

    issues: list[Issue] = []
    issues.extend(_multi_sheet_issues(sheet_names))
    issues.extend(_header_issues(header, raw_header, loaded.has_real_header))
    issues.extend(_row_issues(blank_mask, duplicate_issue))
    issues.extend(_malformed_row_issues(list(getattr(loaded, "malformed_rows", []))))
    issues.extend(_empty_column_issues(empty_columns))

    column_profiles = []
    for name in header:
        column_profile, column_issues = _analyze_column(name, frame[name], locale=locale)
        column_profiles.append(column_profile)
        issues.extend(column_issues)

    issues.sort(key=lambda issue: (issue.severity != "warning", issue.code, issue.column or ""))
    return Profile(
        path=str(loaded.path),
        rows=len(frame),
        columns=len(header),
        header=header,
        row_numbers=[int(index) + 2 for index in frame.index],
        column_profiles=column_profiles,
        issues=issues,
        duplicate_rows=duplicate_count,
        duplicate_positions=[position for position, flag in enumerate(duplicate_mask.tolist()) if flag],
        empty_rows=int(blank_mask.sum()) if len(blank_mask) else 0,
        empty_columns=empty_columns,
        missing_total=sum(item.missing for item in column_profiles),
        extra_sheets=extra_sheets,
    )


def _multi_sheet_issues(sheet_names: list[str]) -> list[Issue]:
    if len(sheet_names) <= 1:
        return []
    ignored = sheet_names[1:]
    return [Issue(
        code="multiple_sheets",
        severity="warning",
        fixable=False,
        message=f"workbook has {len(sheet_names)} worksheet(s); only the first sheet ({sheet_names[0]!r}) "
                f"is processed, {len(ignored)} additional sheet(s) ignored",
        count=len(ignored),
        examples=ignored[:MAX_EXAMPLES],
    )]


def _duplicate_mask(work: pd.DataFrame, blank_mask: pd.Series) -> pd.Series:
    """Mark repeated rows; the first occurrence, and blank rows, stay unmarked."""
    if work.empty:
        return pd.Series([], dtype=bool)
    normalized = work.apply(lambda column: column.map(lambda value: str(value).strip()))
    return normalized.duplicated(keep="first") & ~blank_mask


def _header_issues(header: list[str], raw_header: list[str], has_real_header: bool) -> list[Issue]:
    if not has_real_header:
        return []
    issues: list[Issue] = []

    padded = [name for name in raw_header if name != name.strip()]
    if padded:
        issues.append(Issue(
            code="header_whitespace", severity="warning",
            message=f"{len(padded)} column header(s) have leading/trailing whitespace",
            count=len(padded), examples=padded[:MAX_EXAMPLES], fixable=True,
        ))

    duplicates = sorted(name for name, count in Counter(name.strip().lower() for name in raw_header).items() if count > 1)
    if duplicates:
        repeated = [name for name in raw_header if name.strip().lower() in duplicates]
        issues.append(Issue(
            code="header_duplicate", severity="warning",
            message=f"{len(duplicates)} column header name(s) appear more than once",
            count=len(duplicates), examples=repeated[:MAX_EXAMPLES], fixable=True,
        ))

    generated = [name for name in raw_header if not name.strip() or name.strip().lower().startswith("unnamed")]
    if generated:
        issues.append(Issue(
            code="header_unnamed", severity="info",
            message=f"{len(generated)} column header(s) are empty or called 'Unnamed'",
            count=len(generated), examples=generated[:MAX_EXAMPLES], fixable=True,
        ))

    messy = [name for name in raw_header if name.strip() and not re.fullmatch(r"[a-z0-9]+(_[a-z0-9]+)*", name)]
    if messy:
        issues.append(Issue(
            code="header_messy", severity="info",
            message=f"{len(messy)} column header(s) are not clean snake_case (--snake-headers fixes this)",
            count=len(messy), examples=messy[:MAX_EXAMPLES], fixable=False,
        ))
    return issues


def _row_issues(blank_mask: pd.Series, duplicates: list[Issue]) -> list[Issue]:
    issues = list(duplicates)
    empty_rows = int(blank_mask.sum())
    if empty_rows:
        issues.append(Issue(
            code="empty_rows", severity="warning",
            message=f"{empty_rows} row(s) are completely empty",
            count=empty_rows, fixable=True,
        ))
    return issues


def _malformed_row_issues(malformed: list[tuple[int, int, int, list[str]]]) -> list[Issue]:
    """Report rows whose field count differs from the header.

    Line numbers are 1-based file lines: the header is line 1, so the first
    data row is line 2 (or line 1 again when --no-header is used).
    """
    if not malformed:
        return []
    examples = []
    for line_number, expected, actual, overflow in malformed:
        detail = f"line {line_number}: expected {expected} field(s), found {actual}"
        if overflow:
            shown = ", ".join(value.strip() for value in overflow[:3])
            detail += f"; extra field(s) preserved, not relocated: {shown}"
        detail += "; manual review required"
        examples.append(detail)
    return [Issue(
        code="row_field_count", severity="warning", fixable=False,
        message=f"{len(malformed)} row(s) have a field count that differs from the "
                f"{malformed[0][1]}-column header; values left in place, manual review required",
        count=len(malformed), examples=examples[:MAX_EXAMPLES],
    )]


def _empty_column_issues(empty_columns: list[str]) -> list[Issue]:
    if not empty_columns:
        return []
    return [Issue(
        code="empty_columns", severity="warning",
        message=f"{len(empty_columns)} column(s) are completely empty",
        count=len(empty_columns), examples=empty_columns[:MAX_EXAMPLES], fixable=True,
    )]


def _duplicate_issues(work: pd.DataFrame, mask: pd.Series) -> list[Issue]:
    count = int(mask.sum())
    if count == 0:
        return []
    examples = [" | ".join(str(value).strip() for value in row) for row in work[mask].head(MAX_EXAMPLES).values.tolist()]
    return [Issue(
        code="duplicate_rows", severity="warning",
        message=f"{count} row(s) are exact duplicates of an earlier row",
        count=count, examples=examples, fixable=True,
    )]


def _analyze_column(
    name: str,
    column: pd.Series,
    locale: str = "auto",
) -> tuple[ColumnProfile, list[Issue]]:
    """Profile one column and collect its issues in a single pass over raw cells."""
    raw = column.tolist()
    non_empty: list[str] = []
    padded_count = 0
    padded_examples: list[str] = []
    missing = 0

    for value in raw:
        if values.is_null(value):
            missing += 1
            continue
        text = value if isinstance(value, str) else str(value)
        non_empty.append(text)
        if text != text.strip():
            padded_count += 1
            if len(padded_examples) < MAX_EXAMPLES:
                padded_examples.append(text)

    hyphen_order = values.infer_hyphen_date_order(non_empty)
    types_seen: dict[str, int] = {}
    type_cache: dict[str, str] = {}
    for text in non_empty:
        stripped = text.strip()
        kind = type_cache.get(stripped)
        if kind is None:
            kind = cell_type(stripped, hyphen_order=hyphen_order)
            if len(type_cache) < values.MAX_COLUMN_CACHE:
                type_cache[stripped] = kind
        types_seen[kind] = types_seen.get(kind, 0) + 1

    inferred = "empty"
    if types_seen:
        ranked = Counter(types_seen).most_common()
        inferred = ranked[0][0] if len(ranked) == 1 else "mixed"

    column_profile = ColumnProfile(
        name=name,
        inferred_type=inferred,
        missing=missing,
        values_seen=len(non_empty),
        types_seen=types_seen,
    )

    issues: list[Issue] = []
    if missing:
        issues.append(Issue(
            code="missing_values", column=name, count=missing, fixable=False,
            severity="warning" if missing == len(raw) else "info",
            message=f"{missing} missing value(s) ({column_profile.missing_percent:.0f}%)",
        ))
    if padded_count:
        issues.append(Issue(
            code="whitespace", column=name, count=padded_count, fixable=True, severity="warning",
            message=f"{padded_count} value(s) have leading/trailing whitespace",
            examples=padded_examples,
        ))
    if inferred == "mixed":
        issues.append(_mixed_type_issue(name, column_profile, non_empty, hyphen_order=hyphen_order))
    issues.extend(_date_issues(name, column_profile, non_empty, hyphen_order=hyphen_order))
    issues.extend(_number_issues(name, column_profile, non_empty, locale=locale))
    return column_profile, issues


def _profile_column(name: str, column: pd.Series) -> ColumnProfile:
    profile, _ = _analyze_column(name, column)
    return profile


def _column_issues(
    name: str,
    column: pd.Series,
    column_profile: ColumnProfile,
    locale: str = "auto",
) -> list[Issue]:
    _, issues = _analyze_column(name, column, locale=locale)
    return issues


def _mixed_type_issue(
    name: str,
    column_profile: ColumnProfile,
    non_empty: list[str],
    hyphen_order: str = "standalone",
) -> Issue:
    ranked = Counter(column_profile.types_seen).most_common()
    majority = ranked[0][0]
    minority_types = [kind for kind, _ in ranked[1:]]
    minority_values = [
        value.strip()
        for value in non_empty
        if values.is_null(value) or cell_type(value, hyphen_order=hyphen_order) in minority_types
    ]
    detail = ", ".join(f"{kind} {count}" for kind, count in ranked)
    return Issue(
        code="mixed_types", column=name, severity="warning", fixable=False,
        message=f"mixed types ({detail})",
        count=len(minority_values),
        examples=[f"{value} ({cell_type(value, hyphen_order=hyphen_order)})" for value in minority_values[:MAX_EXAMPLES]],
    )


def _date_issues(
    name: str,
    column_profile: ColumnProfile,
    non_empty: list[str],
    hyphen_order: str = "standalone",
) -> list[Issue]:
    styles: Counter[str] = Counter()
    examples: list[str] = []
    rejected: list[str] = []
    rejected_seen: set[str] = set()
    date_cache: dict[str, tuple[Any, str] | None] = {}
    reject_cache: dict[str, str | None] = {}

    for value in non_empty:
        stripped = value.strip()
        if len(stripped) < 6:
            continue
        if stripped in date_cache:
            parsed = date_cache[stripped]
        else:
            parsed = values.parse_text_date(stripped, hyphen_order=hyphen_order)
            if len(date_cache) < values.MAX_COLUMN_CACHE:
                date_cache[stripped] = parsed
        if parsed is not None:
            parsed_date, style = parsed
            styles[style] += 1
            if style != "iso" and len(examples) < MAX_EXAMPLES:
                examples.append(f"{stripped} -> {parsed_date.isoformat()}")
            continue
        if "/" in stripped or "-" in stripped:
            if stripped in reject_cache:
                reason = reject_cache[stripped]
            else:
                reason = values.date_reject_reason(stripped, hyphen_order=hyphen_order)
                if len(reject_cache) < values.MAX_COLUMN_CACHE:
                    reject_cache[stripped] = reason
            if reason is not None:
                detail = f"{stripped}: {reason}"
                if detail not in rejected_seen:
                    rejected_seen.add(detail)
                    rejected.append(detail)

    non_iso_count = sum(count for style, count in styles.items() if style != "iso")
    issues: list[Issue] = []
    # A column where every date-like value failed to parse still needs the
    # explanation, so this runs even when no value parsed at all.
    if len(styles) > 1:
        issues.append(Issue(
            code="date_formats", column=name, severity="warning", fixable=True,
            message=f"inconsistent date formats ({', '.join(sorted(styles))})",
            count=non_iso_count,
            examples=examples,
        ))
    elif non_iso_count:
        issues.append(Issue(
            code="date_not_iso", column=name, severity="info", fixable=True,
            message=f"{non_iso_count} date(s) are not ISO (YYYY-MM-DD)",
            count=non_iso_count, examples=examples,
        ))
    if rejected:
        issues.append(Issue(
            code="date_unparsed", column=name, severity="warning", fixable=False,
            message=f"{len(rejected)} distinct date-like value(s) could not be parsed; "
                    "original value preserved, manual review required",
            count=len(rejected), examples=rejected[:MAX_EXAMPLES],
        ))
    return issues


def _number_issues(
    name: str,
    column_profile: ColumnProfile,
    non_empty: list[str],
    locale: str = "auto",
) -> list[Issue]:
    formatted_count, formatted_examples, ambiguous, currencies = values.summarize_column_numbers(
        non_empty, locale=locale, max_examples=MAX_EXAMPLES
    )

    issues: list[Issue] = []
    if formatted_count:
        kind = "number" if column_profile.inferred_type in ("int", "float") else "text"
        issues.append(Issue(
            code="numbers_as_text", column=name, severity="warning", fixable=True,
            message=f"{formatted_count} {kind} value(s) stored as text (thousands separators, currency or percent)",
            count=formatted_count, examples=formatted_examples,
        ))
    if ambiguous:
        issues.append(Issue(
            code="ambiguous_numbers", column=name, severity="warning", fixable=False,
            message=f"{len(ambiguous)} distinct numeric value(s) have an ambiguous or conflicting separator format; "
                    "original value preserved, pass --locale or review manually",
            count=len(ambiguous), examples=ambiguous[:MAX_EXAMPLES],
        ))
    if len(currencies) > 1:
        ranked_currencies = Counter(currencies).most_common()
        summary = ", ".join(f"{code} ({count})" for code, count in ranked_currencies)
        issues.append(Issue(
            code="mixed_currencies", column=name, severity="warning", fixable=False,
            message=f"mixed currencies in column ({summary}); numeric values normalized without currency conversion",
            count=len(currencies), examples=list(currencies.keys())[:MAX_EXAMPLES],
        ))
    return issues


def debug_counts(column: pd.Series) -> dict[str, int]:
    """Helper for tests: how many cells of each type a column holds."""
    return dict(Counter(cell_type(value) for value in column.tolist()))
