"""Tests for the command line: exit codes, flags, output files, friendly errors."""

from pathlib import Path

import pytest

from conftest import FIXTURES
from csv_doctor.cli import EXIT_ERROR, EXIT_FINDINGS, EXIT_OK, main


def test_analyze_prints_report_and_exit_1_for_findings(capsys):
    code = main([str(FIXTURES / "messy_customers.csv")])
    out = capsys.readouterr().out
    assert code == EXIT_FINDINGS
    assert "File:" in out
    assert "Columns" in out
    assert "Issues" in out


def test_clean_file_exits_zero(tmp_path, capsys):
    path = tmp_path / "clean.csv"
    path.write_text("name,age\nana,31\nbob,42\n", encoding="utf-8")
    assert main([str(path)]) == EXIT_OK


def test_fix_writes_cleaned_file(tmp_path, capsys):
    output = tmp_path / "out.csv"
    code = main([str(FIXTURES / "messy_customers.csv"), "--fix", "-o", str(output)])
    assert code == EXIT_FINDINGS
    assert output.exists()
    out = capsys.readouterr().out
    assert "Fixes applied" in out
    assert "Cleaned file written to" in out


def test_fix_cleans_whitespace_in_output(tmp_path):
    output = tmp_path / "out.csv"
    main([str(FIXTURES / "messy_customers.csv"), "--fix", "-o", str(output)])
    text = output.read_text(encoding="utf-8")
    assert "  Ana Maria Perez " not in text
    assert "Ana Maria Perez" in text


def test_report_writes_self_contained_html(tmp_path, capsys):
    report = tmp_path / "report.html"
    main([str(FIXTURES / "messy_customers.csv"), "--report", str(report)])
    html = report.read_text(encoding="utf-8")
    assert html.startswith("<!DOCTYPE html>")
    assert "<style>" in html
    assert "csv-doctor report" in html
    assert "http://" not in html.replace("http://www.w3.org", "")


def test_snake_headers_flag(tmp_path):
    output = tmp_path / "out.csv"
    main([str(FIXTURES / "messy_customers.csv"), "--fix", "-o", str(output), "--snake-headers"])
    header = output.read_text(encoding="utf-8").splitlines()[0]
    assert header.startswith("customer_id,")


def test_keep_duplicates_flag(tmp_path, capsys):
    source = tmp_path / "dupes.csv"
    source.write_text("name,age\nana,31\nana,31\nbob,42\n", encoding="utf-8")
    output = tmp_path / "out.csv"
    main([str(source), "--fix", "-o", str(output), "--keep-duplicates"])
    out = capsys.readouterr().out
    assert "kept (--keep-duplicates)" in out
    assert len(output.read_text(encoding="utf-8").splitlines()) == 4

    dropped = tmp_path / "dropped.csv"
    main([str(source), "--fix", "-o", str(dropped)])
    assert len(dropped.read_text(encoding="utf-8").splitlines()) == 3


def test_missing_file_is_friendly_error(capsys):
    code = main(["does-not-exist.csv"])
    captured = capsys.readouterr()
    assert code == EXIT_ERROR
    assert "File not found" in captured.err
    assert "Traceback" not in captured.err


def test_unsupported_extension_is_friendly_error(tmp_path, capsys):
    path = tmp_path / "notes.txt"
    path.write_text("hello", encoding="utf-8")
    code = main([str(path)])
    captured = capsys.readouterr()
    assert code == EXIT_ERROR
    assert "Unsupported file type" in captured.err
    assert "Traceback" not in captured.err


def test_bad_encoding_is_friendly_error(capsys):
    code = main([str(FIXTURES / "messy_customers.csv"), "--encoding", "no-such-codec"])
    captured = capsys.readouterr()
    assert code == EXIT_ERROR
    assert "Could not read" in captured.err
    assert "Traceback" not in captured.err


def test_no_header_treats_first_row_as_data(capsys):
    code = main([str(FIXTURES / "messy_customers.csv"), "--no-header"])
    out = capsys.readouterr().out
    assert "column_1" in out
    assert code in (EXIT_OK, EXIT_FINDINGS)


def test_explicit_delimiter_is_used(tmp_path, capsys):
    path = tmp_path / "pipe.csv"
    path.write_text("name|age\nana|31\n", encoding="utf-8")
    main([str(path), "--delimiter", "|"])
    out = capsys.readouterr().out
    assert "delimiter='|'" in out
    assert "name" in out


def test_help_exits_zero(capsys):
    code = main(["--help"])
    captured = capsys.readouterr()
    assert code == EXIT_OK
    assert "usage: csv-doctor" in captured.out


def test_version_exits_zero(capsys):
    code = main(["--version"])
    captured = capsys.readouterr()
    assert code == EXIT_OK
    assert "csv-doctor" in captured.out


def test_unicode_output_preserved_when_stream_supports_utf8(tmp_path, capsys):
    path = tmp_path / "unicode_cities.csv"
    path.write_text(
        'city,amount\n"  Zürich ","₹1,200"\n" 東京 ","€500"\n" नमस्ते ","£250"\n',
        encoding="utf-8",
    )
    code = main([str(path)])
    out = capsys.readouterr().out
    assert code == EXIT_FINDINGS
    for token in ("₹", "€", "£", "Zürich", "東京", "नमस्ते"):
        assert token in out


def test_cp1252_console_encoding_falls_back_safely(tmp_path, monkeypatch):
    import io
    import sys

    path = tmp_path / "unicode_cp1252.csv"
    path.write_text(
        'city,amount\n"  Zürich ","₹1,200"\n" 東京 ","€500"\n" नमस्ते ","£250"\n',
        encoding="utf-8",
    )
    raw_out = io.BytesIO()
    raw_err = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw_out, encoding="cp1252", errors="strict"))
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(raw_err, encoding="cp1252", errors="strict"))

    code = main([str(path)])
    sys.stdout.flush()
    sys.stderr.flush()
    out = raw_out.getvalue().decode("cp1252")
    assert code == EXIT_FINDINGS
    assert raw_err.getvalue() == b""
    assert "Zürich" in out
    assert "£" in out
    assert "\\u20b9" in out  # ₹ preserved as lossless escape fallback
    assert "\\u6771\\u4eac" in out  # 東京 preserved as lossless escape fallback


def test_output_redirected_to_file_under_cp1252(tmp_path):
    import os
    import subprocess
    import sys

    path = tmp_path / "redirect.csv"
    path.write_text('city,amount\n"  Zürich ","₹1,200"\n"東京","€500"\n"नमस्ते","£250"\n', encoding="utf-8")
    out_file = tmp_path / "redirected.txt"
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    with out_file.open("w", encoding="cp1252") as handle:
        res = subprocess.run(
            [sys.executable, "-m", "csv_doctor", str(path)],
            stdout=handle,
            stderr=subprocess.PIPE,
            env=env,
        )
    assert res.returncode == EXIT_FINDINGS
    assert res.stderr == b""
    text = out_file.read_text(encoding="cp1252")
    assert "Columns" in text
    assert "Issues (" in text


def test_unicode_error_message_under_cp1252(tmp_path, monkeypatch):
    import io
    import sys

    missing = tmp_path / "missing_₹_東京_नमस्ते.csv"
    raw_err = io.BytesIO()
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(raw_err, encoding="cp1252", errors="strict"))

    code = main([str(missing)])
    sys.stderr.flush()
    err = raw_err.getvalue().decode("cp1252")
    assert code == EXIT_ERROR
    assert "error: File not found:" in err
    assert "\\u20b9" in err


def test_large_profiling_output_under_cp1252(tmp_path, monkeypatch):
    import io
    import sys

    path = tmp_path / "large_unicode.csv"
    rows = ['city,amount\n'] + ['"  Zürich ","₹1,200"\n' for _ in range(5000)]
    path.write_text("".join(rows), encoding="utf-8")

    raw_out = io.BytesIO()
    raw_err = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw_out, encoding="cp1252", errors="strict"))
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(raw_err, encoding="cp1252", errors="strict"))

    code = main([str(path)])
    sys.stdout.flush()
    out = raw_out.getvalue().decode("cp1252")
    assert code == EXIT_FINDINGS
    assert raw_err.getvalue() == b""
    assert "Shape:     5000 data rows x 2 columns" in out
    assert "\\u20b91,200" in out
