"""Apply the safe fixes to a DataFrame and record exactly what changed.

Only these fixes are ever applied:

1. trim whitespace in values
2. remove completely empty rows
3. remove completely empty columns
4. remove exact duplicate rows (unless --keep-duplicates)
5. normalize headers to snake_case (only with --snake-headers)
6. convert recognized dates to ISO YYYY-MM-DD
7. convert formatted numbers ("$1,200", "12%") to plain numbers
8. normalize booleans (yes/no, 1/0...) to True/False

Every change is counted and returned in the FixLog so the user can see
exactly what happened to their data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from . import values
from .profiler import Profile

SNAKE_HEADER_RE = re.compile(r"[^a-z0-9]+")
# Columns that look like an identifier must keep leading zeros ("007" is not 7).
ID_HEADER_RE = re.compile(
    r"(^|[^a-z0-9])(id|ids|code|zip|postcode|phone|fax|account|sku|number|no|num|ref|ssn|tin|ein|pin|iban|passport|serial)(?![a-z])",
    re.IGNORECASE,
)
LEADING_ZERO_RE = re.compile(r"^[+-]?0\d+$")


@dataclass
class FixEntry:
    """One fix and how many times it was applied."""

    name: str
    count: int
    column: str | None = None
    examples: list[str] = field(default_factory=list)


@dataclass
class FixLog:
    """The result of applying the fixes."""

    entries: list[FixEntry]
    dataframe: pd.DataFrame
    skipped: list[str]

    def add(self, name: str, count: int, column: str | None = None, examples: list[str] | None = None) -> None:
        if count:
            self.entries.append(FixEntry(name, count, column, (examples or [])[:5]))

    @property
    def fixes_applied(self) -> int:
        return sum(entry.count for entry in self.entries)


def snake_case(name: str) -> str:
    """'Customer Name ' -> 'customer_name'."""
    cleaned = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name).strip())
    cleaned = SNAKE_HEADER_RE.sub("_", cleaned.lower()).strip("_")
    return cleaned or "column"


def unique_headers(names: list[str]) -> list[str]:
    """Add _2, _3... to repeated names so every column stays addressable."""
    unique: list[str] = []
    seen: dict[str, int] = {}
    for name in names:
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        unique.append(name)
    return unique


def apply_fixes(
    frame: pd.DataFrame,
    profile: Profile,
    raw_header: list[str],
    snake_headers: bool = False,
    keep_duplicates: bool = False,
    locale: str = "auto",
) -> FixLog:
    """Run every safe fix once, in a predictable order."""
    log = FixLog(entries=[], dataframe=frame.copy(), skipped=[])
    log.dataframe.columns = list(frame.columns)

    if profile.extra_sheets:
        shown = ", ".join(repr(s) for s in profile.extra_sheets[:5])
        log.skipped.append(
            f"{len(profile.extra_sheets)} additional worksheet(s) ignored ({shown}); only the first sheet was cleaned"
        )
    _fix_headers(log, raw_header, snake_headers)
    _fix_whitespace(log)
    _remove_empty_columns(log, profile.empty_columns)
    _remove_empty_rows(log)
    if keep_duplicates:
        if profile.duplicate_rows:
            log.skipped.append(f"{profile.duplicate_rows} duplicate row(s) kept (--keep-duplicates)")
    else:
        _remove_duplicates(log)
    _fix_column_values(log, locale=locale)
    return log


def _fix_headers(log: FixLog, raw_header: list[str], snake_headers: bool) -> None:
    new_names = unique_headers([snake_case(name) for name in raw_header]) if snake_headers else [
        name.strip() for name in raw_header
    ]
    new_names = unique_headers(new_names)
    changed = [f"{old!r} -> {new!r}" for old, new in zip(raw_header, new_names) if old != new]
    log.dataframe.columns = new_names
    label = "normalized headers to snake_case" if snake_headers else "trimmed header whitespace"
    log.add(label, len(changed), examples=changed)


def _fix_whitespace(log: FixLog) -> None:
    for name in log.dataframe.columns:
        column = log.dataframe[name]
        trimmed = column.map(lambda value: value.strip() if isinstance(value, str) else value)
        changed = column.astype(str) != trimmed.astype(str)
        log.add("trimmed whitespace in cells", int(changed.sum()), column=name,
                examples=[str(value) for value in column[changed].head(5).tolist()])
        log.dataframe[name] = trimmed


def _remove_empty_columns(log: FixLog, empty_columns: list[str]) -> None:
    present = [name for name in empty_columns if name in log.dataframe.columns]
    log.dataframe = log.dataframe.drop(columns=present)
    log.add("removed empty columns", len(present), examples=present)


def _remove_empty_rows(log: FixLog) -> None:
    def is_blank(row: pd.Series) -> bool:
        return all(values.is_null(value) for value in row.tolist())

    mask = log.dataframe.apply(is_blank, axis=1) if len(log.dataframe) else pd.Series([], dtype=bool)
    log.dataframe = log.dataframe.loc[~mask]
    log.add("removed empty rows", int(mask.sum()))


def _remove_duplicates(log: FixLog) -> None:
    normalized = log.dataframe.apply(
        lambda column: column.map(lambda value: str(value).strip() if not values.is_null(value) else "")
    )
    mask = normalized.duplicated(keep="first")
    log.dataframe = log.dataframe.loc[~mask]
    log.add("removed duplicate rows", int(mask.sum()))


def _fix_column_values(log: FixLog, locale: str = "auto") -> None:
    for name in log.dataframe.columns:
        series = log.dataframe[name].map(lambda value: value.strip() if isinstance(value, str) else value)
        keep_as_text = bool(ID_HEADER_RE.search(name))
        series = _convert_dates(log, name, series)
        series = _convert_booleans(log, name, series)
        series = _convert_numbers(log, name, series, keep_as_text, locale=locale)
        log.dataframe[name] = series


def _convert_dates(log: FixLog, name: str, series: pd.Series) -> pd.Series:
    raw_values = series.tolist()
    hyphen_order = values.infer_hyphen_date_order(raw_values)
    converted = 0
    examples: list[str] = []
    date_cache: dict[str, str | None] = {}

    def convert(value: Any) -> Any:
        nonlocal converted
        if values.is_null(value) or not isinstance(value, str):
            return value
        if value in date_cache:
            iso = date_cache[value]
        else:
            iso = values.to_iso_date(value, hyphen_order=hyphen_order)
            if len(date_cache) < values.MAX_COLUMN_CACHE:
                date_cache[value] = iso
        if iso is None or iso == value:
            return value
        converted += 1
        if len(examples) < 5:
            examples.append(f"{value} -> {iso}")
        return iso

    result = series.map(convert)
    log.add("converted dates to ISO YYYY-MM-DD", converted, column=name, examples=examples)
    return result


def _convert_numbers(
    log: FixLog,
    name: str,
    series: pd.Series,
    keep_as_text: bool,
    locale: str = "auto",
) -> pd.Series:
    if keep_as_text:
        return series
    convention = values.infer_column_number_convention(series.tolist(), locale=locale)
    formatted_count = 0
    plain_count = 0
    ambiguous_count = 0
    examples: list[str] = []

    def convert(value: Any) -> Any:
        nonlocal formatted_count, plain_count, ambiguous_count
        if values.is_null(value) or not isinstance(value, str):
            return value
        if LEADING_ZERO_RE.match(value.strip()):
            return value
        analysis = values.analyze_number(value, convention=convention, locale=locale)
        if analysis.status == "ambiguous":
            ambiguous_count += 1
            return value
        if analysis.status != "parsed" or analysis.number is None:
            return value
        number = analysis.number
        result = values.to_python_number(number)
        if number.kind == "plain":
            plain_count += 1
            if str(result) == value:
                return result
        else:
            formatted_count += 1
        if len(examples) < 5:
            examples.append(f"{value} -> {result}")
        return result

    result = series.map(convert)
    log.add("converted formatted numbers to numbers", formatted_count, column=name, examples=examples)
    log.add("converted numeric text to numbers", plain_count, column=name)
    if ambiguous_count:
        log.skipped.append(f"{ambiguous_count} ambiguous number(s) preserved in [{name}]")
    return result


def _as_python_number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def _convert_booleans(log: FixLog, name: str, series: pd.Series) -> pd.Series:
    non_empty = [value for value in series.tolist() if not values.is_null(value)]
    boolean_like = [value for value in non_empty if isinstance(value, str) and values.boolean_value(value) is not None]
    # "1" and "0" could be counts, so they never vote on whether a column is
    # boolean: only unambiguous words ("yes", "no", "true", "on") do. They are
    # still normalized once a column has been decided as boolean.
    deciding = [v for v in boolean_like if v.strip().lower() not in values.NUMERIC_BOOLEAN_TOKENS]
    if not deciding:
        return series
    # Only treat a column as boolean when most of it already looks boolean.
    if len(deciding) < len(non_empty) * 0.5:
        return series

    converted = 0
    examples: list[str] = []

    def convert(value: Any) -> Any:
        nonlocal converted
        if not isinstance(value, str):
            return value
        parsed = values.boolean_value(value)
        if parsed is None:
            return value
        target = "True" if parsed else "False"
        if value.strip() == target:
            return target
        converted += 1
        if len(examples) < 5:
            examples.append(f"{value.strip()} -> {target}")
        return target

    result = series.map(convert)
    log.add("normalized booleans to True/False", converted, column=name, examples=examples)
    return result
