"""Command line entry point: profile a file, and optionally fix and report it."""

from __future__ import annotations

import argparse
import sys
from decimal import Decimal
from pathlib import Path
from typing import TextIO

import pandas as pd

from . import __version__, values
from .errors import CsvDoctorError
from .fixer import apply_fixes
from .loader import load_file
from .profiler import profile_frame
from .report import render_html, render_terminal

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="csv-doctor",
        description="Profile a messy CSV, TSV or Excel file, and optionally fix the safe problems.",
    )
    parser.add_argument("path", help="file to inspect (.csv, .tsv, .xlsx, .xls)")
    parser.add_argument("--fix", action="store_true", help="apply the safe fixes and write a cleaned file")
    parser.add_argument("-o", "--output", metavar="PATH", help="where to write the fixed file (default: <name>.clean.<ext>)")
    parser.add_argument("--report", metavar="PATH", help="write a self-contained HTML report")
    parser.add_argument("--delimiter", help="field separator to use instead of detecting it")
    parser.add_argument("--encoding", help="text encoding to use instead of detecting it")
    parser.add_argument("--no-header", action="store_true", help="treat the first row as data")
    parser.add_argument("--snake-headers", action="store_true", help="rename headers to snake_case when fixing")
    parser.add_argument("--keep-duplicates", action="store_true", help="do not drop duplicate rows when fixing")
    parser.add_argument(
        "--locale",
        default="auto",
        help="number locale to use instead of auto-detecting (e.g. en_US, en_IN, de_DE, fr_FR, de_CH)",
    )
    parser.add_argument("--version", action="version", version=f"csv-doctor {__version__}")
    return parser


def _safe_print(text: str, stream: TextIO | None = None) -> None:
    """Print text to stream, falling back to backslashreplace if encoding fails."""
    target = sys.stdout if stream is None else stream
    try:
        print(text, file=target)
    except UnicodeEncodeError:
        encoding = getattr(target, "encoding", None) or "ascii"
        safe_text = text.encode(encoding, errors="backslashreplace").decode(encoding)
        print(safe_text, file=target)
def _default_output(source: Path) -> Path:
    suffix = ".xlsx" if source.suffix.lower() == ".xls" else source.suffix
    return source.with_name(f"{source.stem}.clean{suffix}")


def _validate_output_path(output: Path) -> None:
    if output.suffix.lower() == ".xls":
        raise CsvDoctorError(
            f"Cannot write native legacy .xls files ({output.name}): native .xls writing is unsupported. "
            "Use a .xlsx or .csv output path instead (for example: -o output.xlsx or -o output.csv)."
        )


def _excel_safe_cell(value: object) -> object:
    """Keep >15-digit numbers as exact text so Excel/openpyxl never rounds them."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, int) and not isinstance(value, bool) and len(str(abs(value))) > 15:
        return str(value)
    return value


def _write_output(frame: pd.DataFrame, output: Path, source: Path) -> None:
    _validate_output_path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.suffix.lower() == ".xlsx":
        frame.map(_excel_safe_cell).to_excel(output, index=False)
    else:
        frame.to_csv(output, index=False)


def run(args: argparse.Namespace) -> int:
    locale = getattr(args, "locale", "auto")
    try:
        values.normalize_locale_name(locale)
    except ValueError as error:
        raise CsvDoctorError(str(error)) from None

    source = Path(args.path)
    loaded = load_file(source, delimiter=args.delimiter, encoding=args.encoding)
    if args.no_header:
        loaded = _without_header(loaded)

    profile = profile_frame(loaded.dataframe, loaded, locale=locale)

    log = None
    output_path: Path | None = None
    if args.fix:
        output_path = Path(args.output) if args.output else _default_output(source)
        _validate_output_path(output_path)
        log = apply_fixes(
            loaded.dataframe,
            profile,
            loaded.raw_header,
            snake_headers=args.snake_headers,
            keep_duplicates=args.keep_duplicates,
            locale=locale,
        )
        _write_output(log.dataframe, output_path, source)

    _safe_print(render_terminal(profile, loaded, log))

    if args.report:
        Path(args.report).write_text(render_html(profile, loaded, log), encoding="utf-8")
        _safe_print(f"\nHTML report written to {args.report}")

    if args.fix and output_path is not None and log is not None:
        _safe_print(f"Cleaned file written to {output_path}")

    return EXIT_FINDINGS if profile.issues else EXIT_OK


def _without_header(loaded):
    """Keep the first row as data, by giving every column a generated name."""
    header_row = pd.DataFrame([loaded.raw_header], columns=loaded.dataframe.columns)
    frame = pd.concat([header_row, loaded.dataframe], ignore_index=True)
    frame.columns = [f"column_{index + 1}" for index in range(len(frame.columns))]
    loaded.dataframe = frame
    loaded.header = list(frame.columns)
    loaded.raw_header = list(frame.columns)
    loaded.has_real_header = False
    return loaded


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_request:
        return int(exit_request.code or 0)

    try:
        return run(args)
    except CsvDoctorError as error:
        _safe_print(f"error: {error}", sys.stderr)
        return EXIT_ERROR
    except OSError as error:
        _safe_print(f"error: {error}", sys.stderr)
        return EXIT_ERROR
    except Exception as error:  # noqa: BLE001 - the CLI promises no tracebacks
        _safe_print(f"error: unexpected failure: {error}", sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
