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

    @property
    def issue_count(self) -> int:
        return len(self.issues)

    @property
    def warning_count(self) -> int:
        return sum(1 for issue in self.issues if issue.severity == "warning")


def cell_type(value: Any) -> str:
    """Classify a single non-empty cell value."""
    text = str(value).strip()
    if not text:
        return "empty"
    if values.boolean_value(text) is not None and values.parse_number(text) is None:
        return "boolean"
    if re.fullmatch(r"[+-]?\d+", text):
        return "int"
    if re.fullmatch(r"[+-]?(?:\d+\.\d*|\.\d+)", text):
        return "float"
    if values.parse_text_date(text) is not None:
        return "date"
    return "string"


def profile_frame(frame: pd.DataFrame, loaded: Any) -> Profile:
    """Run every check on a loaded frame and collect the results."""
    header = list(frame.columns)
    raw_header = list(loaded.raw_header)

    empty_columns = [name for name in header if all(values.is_null(v) for v in frame[name].tolist())]
    work = frame.loc[:, [name for name in header if name not in empty_columns]]
    work = work.dropna(how="all")

    blank_mask = work.apply(lambda row: all(values.is_null(v) for v in row), axis=1)
    duplicate_mask = _duplicate_mask(work, blank_mask)

    issues: list[Issue] = []
    issues.extend(_header_issues(header, raw_header, loaded.has_real_header))
    issues.extend(_row_issues(blank_mask, _duplicate_issues(work, duplicate_mask)))
    issues.extend(_malformed_row_issues(list(getattr(loaded, "malformed_rows", []))))
    issues.extend(_empty_column_issues(empty_columns))

    column_profiles = []
    for name in header:
        column_profile = _profile_column(name, frame[name])
        column_profiles.append(column_profile)
        issues.extend(_column_issues(name, frame[name], column_profile))

    issues.sort(key=lambda issue: (issue.severity != "warning", issue.code, issue.column or ""))
    return Profile(
        path=str(loaded.path),
        rows=len(frame),
        columns=len(header),
        header=header,
        row_numbers=[int(index) + 2 for index in frame.index],
        column_profiles=column_profiles,
        issues=issues,
        duplicate_rows=int(duplicate_mask.sum()),
        duplicate_positions=[position for position, flag in enumerate(duplicate_mask.tolist()) if flag],
        empty_rows=int(blank_mask.sum()),
        empty_columns=empty_columns,
        missing_total=sum(item.missing for item in column_profiles),
    )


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


def _profile_column(name: str, column: pd.Series) -> ColumnProfile:
    raw = column.tolist()
    non_empty = [str(value).strip() for value in raw if not values.is_null(value)]
    types_seen = dict(Counter(cell_type(value) for value in non_empty))
    inferred = "empty"
    if types_seen:
        ranked = Counter(types_seen).most_common()
        inferred = ranked[0][0] if len(ranked) == 1 else "mixed"
    return ColumnProfile(
        name=name,
        inferred_type=inferred,
        missing=sum(1 for value in raw if values.is_null(value)),
        values_seen=len(non_empty),
        types_seen=types_seen,
    )


def _column_issues(name: str, column: pd.Series, column_profile: ColumnProfile) -> list[Issue]:
    issues: list[Issue] = []
    raw = column.tolist()
    non_empty = [str(value) for value in raw if not values.is_null(value)]

    if column_profile.missing:
        issues.append(Issue(
            code="missing_values", column=name, count=column_profile.missing, fixable=False,
            severity="warning" if column_profile.missing == len(raw) else "info",
            message=f"{column_profile.missing} missing value(s) ({column_profile.missing_percent:.0f}%)",
        ))

    padded = [value for value in non_empty if value != value.strip()]
    if padded:
        issues.append(Issue(
            code="whitespace", column=name, count=len(padded), fixable=True, severity="warning",
            message=f"{len(padded)} value(s) have leading/trailing whitespace",
            examples=padded[:MAX_EXAMPLES],
        ))

    if column_profile.inferred_type == "mixed":
        issues.append(_mixed_type_issue(name, column_profile, non_empty))
    issues.extend(_date_issues(name, column_profile, non_empty))
    issues.extend(_number_issues(name, column_profile, non_empty))
    return issues


def _mixed_type_issue(name: str, column_profile: ColumnProfile, non_empty: list[str]) -> Issue:
    ranked = Counter(column_profile.types_seen).most_common()
    majority = ranked[0][0]
    minority_types = [kind for kind, _ in ranked[1:]]
    minority_values = [value.strip() for value in non_empty if values.is_null(value) or cell_type(value) in minority_types]
    detail = ", ".join(f"{kind} {count}" for kind, count in ranked)
    return Issue(
        code="mixed_types", column=name, severity="warning", fixable=False,
        message=f"mixed types ({detail})",
        count=len(minority_values),
        examples=[f"{value} ({cell_type(value)})" for value in minority_values[:MAX_EXAMPLES]],
    )


def _date_issues(name: str, column_profile: ColumnProfile, non_empty: list[str]) -> list[Issue]:
    styles = Counter()
    examples = []
    for value in non_empty:
        parsed = values.parse_text_date(value)
        if parsed is None:
            continue
        parsed_date, style = parsed
        styles[style] += 1
        if style != "iso":
            examples.append(f"{value.strip()} -> {parsed_date.isoformat()}")
    issues: list[Issue] = []
    # A column where every date-like value failed to parse still needs the
    # explanation, so this runs even when no value parsed at all.
    if len(styles) > 1:
        issues.append(Issue(
            code="date_formats", column=name, severity="warning", fixable=True,
            message=f"inconsistent date formats ({', '.join(sorted(styles))})",
            count=sum(count for style, count in styles.items() if style != "iso"),
            examples=examples[:MAX_EXAMPLES],
        ))
    elif examples:
        issues.append(Issue(
            code="date_not_iso", column=name, severity="info", fixable=True,
            message=f"{len(examples)} date(s) are not ISO (YYYY-MM-DD)",
            count=len(examples), examples=examples[:MAX_EXAMPLES],
        ))
    rejected = []
    for value in non_empty:
        reason = values.date_reject_reason(value)
        if reason is not None:
            detail = f"{value.strip()}: {reason}"
            if detail not in rejected:
                rejected.append(detail)
    if rejected:
        issues.append(Issue(
            code="date_unparsed", column=name, severity="warning", fixable=False,
            message=f"{len(rejected)} distinct date-like value(s) could not be parsed; "
                    "original value preserved, manual review required",
            count=len(rejected), examples=rejected[:MAX_EXAMPLES],
        ))
    return issues


def _number_issues(name: str, column_profile: ColumnProfile, non_empty: list[str]) -> list[Issue]:
    formatted = []
    for value in non_empty:
        number = values.parse_number(value)
        if number is not None and number.kind != "plain":
            formatted.append(value.strip())
    if not formatted:
        return []
    kind = "number" if column_profile.inferred_type in ("int", "float") else "text"
    return [Issue(
        code="numbers_as_text", column=name, severity="warning", fixable=True,
        message=f"{len(formatted)} {kind} value(s) stored as text (thousands separators, currency or percent)",
        count=len(formatted), examples=formatted[:MAX_EXAMPLES],
    )]


def debug_counts(column: pd.Series) -> dict[str, int]:
    """Helper for tests: how many cells of each type a column holds."""
    return dict(Counter(cell_type(value) for value in column.tolist()))
