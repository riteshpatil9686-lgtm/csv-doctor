"""Load .csv, .tsv, .xlsx and .xls files, detecting delimiter and encoding.

The loaded data is a pandas DataFrame whose columns are the raw header
strings exactly as they appear in the file (after decoding), followed by
unique names for unnamed columns. Rows that are completely empty are kept
here, because the profiler needs to see and report them.
"""

from __future__ import annotations

import codecs
import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from .errors import CsvDoctorError

SUPPORTED_EXTENSIONS = (".csv", ".tsv", ".xlsx", ".xls")
EXCEL_EXTENSIONS = (".xlsx", ".xls")
DELIMITER_CANDIDATES = (",", ";", "\t", "|")
ENCODING_CANDIDATES = ("utf-16", "utf-8", "cp1252", "latin-1")


@dataclass
class LoadedFile:
    """A loaded file plus the facts about how it was read."""

    path: Path
    dataframe: pd.DataFrame
    kind: str  # "csv" or "excel"
    encoding: str
    delimiter: str | None  # None for Excel input
    header: list[str]  # column names, after making them unique
    raw_header: list[str]  # column names exactly as written in the file
    has_real_header: bool  # False only when --no-header is used
    # Rows whose field count differs from the header: (line_number, expected,
    # actual, overflow). Line numbers are 1-based file lines, so the header is
    # line 1. Values are never moved between columns to hide these.
    malformed_rows: list[tuple[int, int, int, list[str]]] = field(default_factory=list)
    sheet_names: list[str] = field(default_factory=list)


def load_file(path: str | Path, delimiter: str | None = None, encoding: str | None = None) -> LoadedFile:
    """Load any supported file. Overrides win over auto-detection."""
    file_path = Path(path)
    if not file_path.exists():
        raise CsvDoctorError(f"File not found: {file_path}")
    if not file_path.is_file():
        raise CsvDoctorError(f"Not a file: {file_path}")
    if file_path.stat().st_size == 0:
        raise CsvDoctorError(f"File is empty (0 bytes): {file_path}")

    extension = file_path.suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        supported = ", ".join(SUPPORTED_EXTENSIONS)
        raise CsvDoctorError(
            f"Unsupported file type '{extension or '(none)'}' for {file_path.name}.\n"
            f"Supported types: {supported}"
        )

    if extension in EXCEL_EXTENSIONS:
        return _load_excel(file_path, encoding)
    return _load_text(file_path, delimiter, encoding)


def detect_encoding(data: bytes) -> str:
    """Pick the most likely encoding for a file's raw bytes.

    Tried in order: utf-16 (only with a BOM or NUL bytes), utf-8, cp1252 and
    latin-1 (the last one can read almost anything, so it comes last).
    """
    for candidate in ENCODING_CANDIDATES:
        if candidate == "utf-16" and not _looks_like_utf16(data):
            continue
        try:
            data.decode(candidate)
        except UnicodeDecodeError:
            continue
        return candidate
    return "latin-1"


def _detect_encoding_from_file(file_path: Path) -> str:
    """Stream-detect file encoding without loading the entire file into RAM."""
    with file_path.open("rb") as handle:
        head = handle.read(4096)
    is_utf16 = _looks_like_utf16(head)
    for candidate in ENCODING_CANDIDATES:
        if candidate == "utf-16" and not is_utf16:
            continue
        decoder = codecs.getincrementaldecoder(candidate)("strict")
        try:
            with file_path.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        decoder.decode(b"", final=True)
                        break
                    decoder.decode(chunk, final=False)
        except UnicodeDecodeError:
            continue
        return candidate
    return "latin-1"


def _looks_like_utf16(data: bytes) -> bool:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return True
    return len(data) >= 4 and data.count(b"\x00") > len(data) // 4


def detect_delimiter(text: str, default: str = ",") -> str:
    """Guess the column delimiter using Python's csv.Sniffer, with a fallback."""
    lines: list[str] = []
    for line in io.StringIO(text):
        if line.strip():
            lines.append(line.rstrip("\r\n"))
            if len(lines) >= 100:
                break
    if not lines:
        return default
    sample = "\n".join(lines)
    try:
        return csv.Sniffer().sniff(sample, delimiters="".join(DELIMITER_CANDIDATES)).delimiter
    except csv.Error:
        return _counted_delimiter(sample, default)


def _detect_delimiter_from_file(file_path: Path, encoding: str, default: str = ",") -> str:
    """Guess the column delimiter by reading only the first 100 non-empty lines."""
    lines: list[str] = []
    with file_path.open("r", encoding=encoding, newline="") as handle:
        for line in handle:
            if line.strip():
                lines.append(line.rstrip("\r\n"))
                if len(lines) >= 100:
                    break
    if not lines:
        return default
    sample = "\n".join(lines)
    try:
        return csv.Sniffer().sniff(sample, delimiters="".join(DELIMITER_CANDIDATES)).delimiter
    except csv.Error:
        return _counted_delimiter(sample, default)


def _counted_delimiter(sample: str, default: str) -> str:
    """Fallback: the candidate delimiter that splits lines most consistently."""
    best = default
    best_score = 0
    for candidate in DELIMITER_CANDIDATES:
        counts = [line.count(candidate) for line in sample.splitlines()]
        if not counts or max(counts) == 0:
            continue
        if len(set(counts)) == 1:
            score = max(counts) * 2  # same count on every line is a strong signal
        else:
            score = max(set(counts), key=counts.count)
        if score > best_score:
            best, best_score = candidate, score
    return best


def make_unique_names(names: list[str]) -> list[str]:
    """Give unnamed, duplicate and whitespace-padded headers a unique name.

    The names stay as close to the original as possible; the profiler reports
    the messiness, the fixer turns them into snake_case.
    """
    unique: list[str] = []
    seen: dict[str, int] = {}
    for index, raw in enumerate(names):
        name = str(raw).strip() if raw is not None else ""
        if not name or name.lower().startswith("unnamed"):
            name = f"column_{index + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        unique.append(name)
    return unique


def _scan_csv_structure(
    file_path: Path,
    encoding: str,
    delimiter: str,
) -> tuple[int, int, bool, list[tuple[int, int, int, list[str]]]]:
    """Stream logical CSV records once via csv.reader without retaining rows."""
    expected: int | None = None
    widest = 1
    has_overflow = False
    malformed: list[tuple[int, int, int, list[str]]] = []

    with file_path.open("r", encoding=encoding, newline="") as handle:
        reader = csv.reader(handle, delimiter=delimiter)
        prev_line = 0
        for fields in reader:
            start_line = prev_line + 1
            prev_line = reader.line_num
            if not fields or not any(cell.strip() for cell in fields):
                continue
            count = len(fields)
            if expected is None:
                expected = count
                widest = count
                continue
            if count > widest:
                widest = count
            if count > expected:
                has_overflow = True
                if _repairs_overflow(fields[:expected], fields[expected:]):
                    continue
                malformed.append((start_line, expected, count, fields[expected:]))
            elif count < expected:
                malformed.append((start_line, expected, count, []))

    return (expected or 0), widest, has_overflow, malformed


def _load_text_python_fallback(
    file_path: Path,
    encoding: str,
    delimiter: str,
    width: int,
    widest: int,
) -> pd.DataFrame:
    """Fallback parser using pandas Python engine and ragged-row repair."""
    raw = pd.read_csv(
        file_path,
        sep=delimiter,
        encoding=encoding,
        dtype=str,
        keep_default_na=False,
        header=None,
        names=range(widest + 20),
        engine="python",
        on_bad_lines="warn",
    )
    if raw.empty:
        return raw
    raw = _merge_ragged_rows(raw, "", delimiter, expected=width)
    return raw.iloc[:, :width]


def _load_text(file_path: Path, delimiter: str | None, encoding: str | None) -> LoadedFile:
    chosen_encoding = encoding or _detect_encoding_from_file(file_path)
    try:
        chosen_delimiter = delimiter or _detect_delimiter_from_file(file_path, chosen_encoding)
        width, widest, has_overflow, malformed = _scan_csv_structure(
            file_path, chosen_encoding, chosen_delimiter
        )
    except (UnicodeDecodeError, UnicodeError, LookupError) as error:
        raise CsvDoctorError(
            f"Could not read {file_path.name} as {chosen_encoding}: {error}\n"
            "Try another encoding explicitly, for example: --encoding cp1252"
        ) from None
    except csv.Error as error:
        raise CsvDoctorError(
            f"Could not parse {file_path.name} as CSV (delimiter '{chosen_delimiter}'):\n{error}\n"
            "Try a different delimiter, for example: --delimiter ';'"
        ) from None

    if width == 0:
        raise CsvDoctorError(f"No data found in {file_path.name} (it only contains blank lines).")

    try:
        if not has_overflow:
            try:
                raw = pd.read_csv(
                    file_path,
                    sep=chosen_delimiter,
                    encoding=chosen_encoding,
                    dtype=str,
                    keep_default_na=False,
                    na_filter=False,
                    header=None,
                    names=range(width),
                    engine="c",
                )
            except (pd.errors.ParserError, UnicodeError, ValueError):
                raw = _load_text_python_fallback(file_path, chosen_encoding, chosen_delimiter, width, widest)
        else:
            raw = _load_text_python_fallback(file_path, chosen_encoding, chosen_delimiter, width, widest)
    except (UnicodeDecodeError, UnicodeError, LookupError) as error:
        raise CsvDoctorError(
            f"Could not read {file_path.name} as {chosen_encoding}: {error}\n"
            "Try another encoding explicitly, for example: --encoding cp1252"
        ) from None
    except (pd.errors.ParserError, csv.Error) as error:
        raise CsvDoctorError(
            f"Could not parse {file_path.name} as CSV (delimiter '{chosen_delimiter}'):\n{error}\n"
            "Try a different delimiter, for example: --delimiter ';'"
        ) from None

    if raw.empty:
        raise CsvDoctorError(f"No data found in {file_path.name} (it only contains blank lines).")

    raw_header = [_cell_text(value) for value in raw.iloc[0].tolist()]
    frame = raw.iloc[1:].reset_index(drop=True)
    del raw
    frame.columns = make_unique_names(raw_header)

    return LoadedFile(
        path=file_path,
        dataframe=frame,
        kind="csv",
        encoding=chosen_encoding,
        delimiter=chosen_delimiter,
        header=list(frame.columns),
        raw_header=raw_header,
        has_real_header=True,
        malformed_rows=malformed,
    )


def _load_excel(file_path: Path, encoding: str | None) -> LoadedFile:
    try:
        with pd.ExcelFile(file_path) as xls:
            sheet_names = [str(name) for name in xls.sheet_names]
            raw = pd.read_excel(xls, sheet_name=0, header=None, dtype=str, keep_default_na=False)
    except ImportError as error:
        raise CsvDoctorError(
            f"Reading {file_path.suffix} files needs an extra package:\n{error}"
        ) from None
    except Exception as error:  # openpyxl/xlrd raise many different types
        raise CsvDoctorError(f"Could not read {file_path.name} as a spreadsheet: {error}") from None

    if raw.empty:
        raise CsvDoctorError(f"No data found in {file_path.name} (the first sheet is empty).")

    raw_header = [_excel_cell_text(value) for value in raw.iloc[0].tolist()]
    frame = raw.iloc[1:].copy()
    frame.columns = make_unique_names(raw_header)
    frame = frame.reset_index(drop=True)
    frame = frame.map(_excel_cell_text)

    return LoadedFile(
        path=file_path,
        dataframe=frame,
        kind="excel",
        encoding=encoding or "not applicable (Excel)",
        delimiter=None,
        header=list(frame.columns),
        raw_header=raw_header,
        has_real_header=True,
        sheet_names=sheet_names,
    )


def _field_count(text: str, delimiter: str) -> int:
    """How many fields the first non-empty line has: the expected width."""
    for line in text.splitlines():
        if line.strip():
            return len(next(csv.reader([line], delimiter=delimiter)))
    return 1


def _extra_field_limit(text: str, delimiter: str) -> int:
    """Wide enough column count so no row is dropped for having extra fields."""
    widest = max((len(next(csv.reader([line], delimiter=delimiter), [])) for line in text.splitlines()), default=1)
    return widest + 20


def _malformed_rows(text: str, delimiter: str, expected: int) -> list[tuple[int, int, int, list[str]]]:
    """Rows whose raw field count differs from the header width.

    Line numbers are 1-based file lines, matching what an editor shows, so the
    header is line 1. The overflow is the extra fields, in file order; nothing
    is moved into other columns. Short rows report an empty overflow.
    """
    found: list[tuple[int, int, int, list[str]]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        fields = next(csv.reader([line], delimiter=delimiter), [])
        if len(fields) > expected and _repairs_overflow(fields[:expected], fields[expected:]):
            continue  # an unquoted thousands separator, which --fix rejoins
        if len(fields) != expected:
            found.append((line_number, expected, len(fields), fields[expected:]))
    return found


def _repairs_overflow(row: list[str], overflow: list[str]) -> bool:
    """True when _repair_row absorbs every extra field without appending one."""
    return len(_repair_row(row, overflow)) == len(row)


def _merge_ragged_rows(
    raw: pd.DataFrame,
    text: str,
    delimiter: str,
    expected: int | None = None,
) -> pd.DataFrame:
    """Put unquoted thousands separators back where they belong.

    In ``1,Bob,$1,200,West`` the comma inside 1,200 makes pandas see one
    field too many. We rejoin such pairs (a complete number followed by a
    3-digit group) and drop the empty overflow columns.
    """
    if raw.empty:
        return raw
    if expected is None:
        expected = _field_count(text, delimiter)
    rows: list[list[str]] = []
    for values in raw.astype(object).where(raw.notna(), "").astype(str).values.tolist():
        row = list(values[:expected])
        overflow = [value for value in values[expected:] if value.strip() != ""]
        if overflow:
            row = _repair_row(row, overflow, expected)
        rows.append(row)
    width = max(expected, *(len(row) for row in rows))
    return pd.DataFrame([row + [""] * (width - len(row)) for row in rows], dtype=str)


# A field that starts a currency amount: "$1", "USD 12", "€3". Only these
# can be the left half of a comma-formatted number; a bare "3" or "12" is
# just an integer, so joining "3" with the next field would be a guess.
NUMBER_PREFIX_RE = re.compile(
    r"^(?:[+-]?\(?(?:US\$|CA\$|AU\$|C\$|A\$|[$€£¥₹]|USD|INR|EUR|GBP|JPY|CHF|CAD|AUD)\s*[+-]?\d[\d.]*)$",
    re.IGNORECASE,
)


THOUSANDS_GROUP_RE = re.compile(r"^\d{3}(?:\.\d+)?$")


def _is_thousands_group(text: str) -> bool:
    """True for the "200" in a split "$1,200" — but not for "1,2" or a word."""
    return bool(THOUSANDS_GROUP_RE.match(text.strip()))


def _repair_row(row: list[str], overflow: list[str], slot: int | None = None) -> list[str]:
    """Put an unquoted comma back inside the number it split.

    In ``1,Bob,$1,200,West`` the comma inside 1,200 makes pandas read one
    field too many: the row ends with ``"$1", "200"`` and ``"West"`` spills
    into the overflow. If the row's last cell starts a currency amount the
    first extra field is its thousands group, so the two are joined; any
    later extra field is appended so no data is silently lost.
    """
    repaired = [str(cell) for cell in row]
    for extra in overflow:
        piece = str(extra).strip()
        if _is_thousands_group(repaired[-1] if repaired else ""):
            prefix = repaired[-2] if len(repaired) > 1 else ""
            if NUMBER_PREFIX_RE.match(prefix.strip()):
                repaired[-2] = prefix.strip() + "," + repaired[-1].strip()
                del repaired[-1]
                repaired.append(piece)
                continue
        repaired.append(piece)
    return repaired


_MIDNIGHT_ISO_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T]00:00:00(?:\.0+)?$")


def _excel_cell_text(value: object) -> str:
    """Turn an Excel cell into text, normalizing midnight dates while keeping times."""
    text = _cell_text(value)
    match = _MIDNIGHT_ISO_RE.match(text)
    return match.group(1) if match else text


def _cell_text(value: object) -> str:
    """Turn an Excel cell into text, preserving non-midnight datetimes intact."""
    if value is None or (isinstance(value, float) and value != value):
        return ""
    if isinstance(value, (pd.Timestamp, datetime)):
        if value.hour == 0 and value.minute == 0 and value.second == 0 and value.microsecond == 0:
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)
