"""Command line entry point: profile a file, and optionally fix and report it."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from . import __version__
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
    parser.add_argument("--version", action="version", version=f"csv-doctor {__version__}")
    return parser


def _default_output(source: Path) -> Path:
    return source.with_name(f"{source.stem}.clean{source.suffix}")


def _write_output(frame: pd.DataFrame, output: Path, source: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.suffix.lower() in (".xlsx", ".xls"):
        frame.to_excel(output, index=False)
    else:
        frame.to_csv(output, index=False)


def run(args: argparse.Namespace) -> int:
    source = Path(args.path)
    loaded = load_file(source, delimiter=args.delimiter, encoding=args.encoding)
    if args.no_header:
        loaded = _without_header(loaded)

    profile = profile_frame(loaded.dataframe, loaded)

    log = None
    if args.fix:
        log = apply_fixes(
            loaded.dataframe,
            profile,
            loaded.raw_header,
            snake_headers=args.snake_headers,
            keep_duplicates=args.keep_duplicates,
        )
        _write_output(log.dataframe, Path(args.output) if args.output else _default_output(source), source)

    print(render_terminal(profile, loaded, log))

    if args.report:
        Path(args.report).write_text(render_html(profile, loaded, log), encoding="utf-8")
        print(f"\nHTML report written to {args.report}")

    if args.fix and log is not None:
        target = args.output or str(_default_output(source))
        print(f"Cleaned file written to {target}")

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
        print(f"error: {error}", file=sys.stderr)
        return EXIT_ERROR
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as error:  # noqa: BLE001 - the CLI promises no tracebacks
        print(f"error: unexpected failure: {error}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
