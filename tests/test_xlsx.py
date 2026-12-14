"""Dedicated regression tests for XLSX loading, profiling, safety, and cleaning."""

from __future__ import annotations

from datetime import date, datetime

import openpyxl
import pytest

from csv_doctor.cli import EXIT_ERROR, EXIT_FINDINGS, main as cli_main
from csv_doctor.errors import CsvDoctorError
from csv_doctor.fixer import apply_fixes
from csv_doctor.loader import load_file
from csv_doctor.profiler import profile_frame


def _write_xlsx(path, sheets: dict[str, list[list[object]]]) -> None:
    wb = openpyxl.Workbook()
    first = True
    for title, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(title)
        if first:
            ws.title = title
            first = False
        for row in rows:
            ws.append(row)
    wb.save(path)


def _read_xlsx_rows(path) -> list[list[object]]:
    wb = openpyxl.load_workbook(path, data_only=False, read_only=True)
    try:
        ws = wb[wb.sheetnames[0]]
        return [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()


def test_xlsx_basic_load_profile_and_clean_reopen(tmp_path):
    in_path = tmp_path / "orders.xlsx"
    _write_xlsx(
        in_path,
        {
            "Orders": [
                ["customer_id", "amount", "active"],
                ["00045", "₹1,250.50", "Yes"],
                ["00046", "2500", "no"],
            ]
        },
    )
    loaded = load_file(in_path)
    assert loaded.kind == "excel"
    assert loaded.sheet_names == ["Orders"]
    profile = profile_frame(loaded.dataframe, loaded)
    assert profile.rows == 2
    assert profile.columns == 3

    rc = cli_main([str(in_path), "--fix"])
    assert rc == EXIT_FINDINGS
    default_out = tmp_path / "orders.clean.xlsx"
    assert default_out.exists()

    reopened = _read_xlsx_rows(default_out)
    assert reopened[0] == ["customer_id", "amount", "active"]
    assert reopened[1] == ["00045", 1250.5, "True"]
    assert reopened[2] == ["00046", 2500, "False"]


def test_xlsx_leading_zeros_long_ints_and_high_precision_decimals(tmp_path):
    in_path = tmp_path / "precision.xlsx"
    out_path = tmp_path / "precision_out.xlsx"
    _write_xlsx(
        in_path,
        {
            "Sheet1": [
                ["order_number", "postal_code", "amount"],
                ["00045", "01234", "9999999999999999.99"],
                ["00046", "00700", "12345678901234567890"],
                ["00047", "560001", "₹99,99,99,99,99,99,999.99"],
                ["00048", "10001", "-123456789012345678.98765"],
            ]
        },
    )
    rc = cli_main([str(in_path), "--fix", "-o", str(out_path)])
    assert rc == EXIT_FINDINGS

    rows = _read_xlsx_rows(out_path)
    assert rows[1] == ["00045", "01234", "9999999999999999.99"]
    assert rows[2] == ["00046", "00700", "12345678901234567890"]
    assert rows[3] == ["00047", "560001", "999999999999999.99"]
    assert rows[4] == ["00048", "10001", "-123456789012345678.98765"]


def test_xlsx_native_date_midnight_and_non_midnight_datetime_preserved(tmp_path):
    in_path = tmp_path / "dates.xlsx"
    out_path = tmp_path / "dates_out.xlsx"
    _write_xlsx(
        in_path,
        {
            "Events": [
                ["event", "date_only", "midnight_dt", "non_midnight_dt"],
                ["A", date(2024, 5, 1), datetime(2024, 5, 2, 0, 0, 0), datetime(2024, 5, 3, 14, 30, 15)],
                ["B", "15/06/2024", "2024-06-16", datetime(2024, 6, 17, 9, 5, 0)],
            ]
        },
    )
    loaded = load_file(in_path)
    assert loaded.dataframe.loc[0, "date_only"] == "2024-05-01"
    assert loaded.dataframe.loc[0, "midnight_dt"] == "2024-05-02"
    assert loaded.dataframe.loc[0, "non_midnight_dt"] == "2024-05-03 14:30:15"

    rc = cli_main([str(in_path), "--fix", "-o", str(out_path)])
    assert rc == EXIT_FINDINGS
    rows = _read_xlsx_rows(out_path)
    # Date-only and midnight datetime normalize to YYYY-MM-DD; non-midnight time is never truncated.
    assert rows[1] == ["A", "2024-05-01", "2024-05-02", "2024-05-03 14:30:15"]
    assert rows[2] == ["B", "2024-06-15", "2024-06-16", "2024-06-17 09:05:00"]

    # Midnight datetime column alone must not emit date_not_iso or date_formats warnings.
    midnight_only = tmp_path / "midnight_only.xlsx"
    _write_xlsx(
        midnight_only,
        {
            "Sheet1": [
                ["dt"],
                [date(2024, 5, 1)],
                [datetime(2024, 5, 2, 0, 0, 0)],
            ]
        },
    )
    lf_m = load_file(midnight_only)
    prof_m = profile_frame(lf_m.dataframe, lf_m)
    assert all(i.code not in ("date_not_iso", "date_formats", "date_unparsed") for i in prof_m.issues)


def test_xlsx_preserves_literal_null_tokens_vs_blank_cells(tmp_path):
    in_path = tmp_path / "nulls.xlsx"
    out_path = tmp_path / "nulls_out.xlsx"
    _write_xlsx(
        in_path,
        {
            "Sheet1": [
                ["id", "notes"],
                ["1", "N/A"],
                ["2", "null"],
                ["3", "NA"],
                ["4", "None"],
                ["5", None],
                ["6", "ok"],
            ]
        },
    )
    loaded = load_file(in_path)
    assert loaded.dataframe["notes"].tolist() == ["N/A", "null", "NA", "None", "", "ok"]

    profile = profile_frame(loaded.dataframe, loaded)
    assert profile.missing_total == 5

    cli_main([str(in_path), "--fix", "-o", str(out_path)])
    rows = _read_xlsx_rows(out_path)
    assert [r[1] for r in rows[1:]] == ["N/A", "null", "NA", "None", None, "ok"]


def test_xlsx_currencies_percentages_and_mixed_dmy_hyphen_dates(tmp_path):
    in_path = tmp_path / "mixed.xlsx"
    out_path = tmp_path / "mixed_out.xlsx"
    _write_xlsx(
        in_path,
        {
            "Sheet1": [
                ["order_date", "amount", "discount"],
                ["27-01-2021", "$1,250.50", "5%"],
                ["10-05-2022", "₹2,500", "12.5%"],
                ["22/02/2021", "CHF 300.00", "0.15"],
                ["2021-03-07", "€400.00", "0%"],
            ]
        },
    )
    loaded = load_file(in_path)
    profile = profile_frame(loaded.dataframe, loaded)
    codes = {i.code for i in profile.issues}
    assert "date_formats" in codes
    assert "mixed_currencies" in codes
    assert "numbers_as_text" in codes

    cli_main([str(in_path), "--fix", "-o", str(out_path)])
    rows = _read_xlsx_rows(out_path)
    assert rows[1] == ["2021-01-27", 1250.5, 0.05]
    assert rows[2] == ["2022-05-10", 2500, 0.125]
    assert rows[3] == ["2021-02-22", 300, 0.15]
    assert rows[4] == ["2021-03-07", 400, 0]


def test_xlsx_duplicates_keep_duplicates_empty_rows_and_empty_columns(tmp_path):
    in_path = tmp_path / "dups_empty.xlsx"
    out_dedup = tmp_path / "dedup.xlsx"
    out_keep = tmp_path / "keep.xlsx"
    _write_xlsx(
        in_path,
        {
            "Sheet1": [
                ["name", "blank_col", "val"],
                ["Ana", None, "10"],
                [None, None, None],
                ["  Ana ", None, "10"],
                ["Bob", None, "20"],
            ]
        },
    )
    cli_main([str(in_path), "--fix", "-o", str(out_dedup)])
    dedup_rows = _read_xlsx_rows(out_dedup)
    assert dedup_rows == [["name", "val"], ["Ana", 10], ["Bob", 20]]

    cli_main([str(in_path), "--fix", "--keep-duplicates", "-o", str(out_keep)])
    keep_rows = _read_xlsx_rows(out_keep)
    assert keep_rows == [["name", "val"], ["Ana", 10], ["Ana", 10], ["Bob", 20]]


def test_xlsx_multiple_worksheets_emit_warning_and_skip_note(tmp_path):
    in_path = tmp_path / "multisheet.xlsx"
    out_path = tmp_path / "multisheet_out.xlsx"
    _write_xlsx(
        in_path,
        {
            "Primary": [["id", "val"], ["1", "10"]],
            "Summary": [["note"], ["ignored"]],
            "Extra": [["x"], ["y"]],
        },
    )
    loaded = load_file(in_path)
    assert loaded.sheet_names == ["Primary", "Summary", "Extra"]
    profile = profile_frame(loaded.dataframe, loaded)
    issues = [i for i in profile.issues if i.code == "multiple_sheets"]
    assert len(issues) == 1
    assert issues[0].severity == "warning"
    assert issues[0].fixable is False
    assert issues[0].count == 2
    assert issues[0].examples == ["Summary", "Extra"]

    log = apply_fixes(loaded.dataframe, profile, loaded.raw_header)
    assert any("additional worksheet(s) ignored" in msg for msg in log.skipped)

    rc = cli_main([str(in_path), "--fix", "-o", str(out_path)])
    assert rc == EXIT_FINDINGS


def test_xlsx_header_validation_duplicate_unnamed_whitespace_and_messy(tmp_path):
    in_path = tmp_path / "bad_headers.xlsx"
    _write_xlsx(
        in_path,
        {
            "Sheet1": [
                ["  Name ", "name", "", "Order Amount"],
                ["Ana", "Ana2", "x", "100"],
            ]
        },
    )
    loaded = load_file(in_path)
    assert loaded.has_real_header is True
    profile = profile_frame(loaded.dataframe, loaded)
    codes = {i.code for i in profile.issues}
    assert {"header_whitespace", "header_duplicate", "header_unnamed", "header_messy"} <= codes


def test_xlsx_html_report_generation_and_escaping(tmp_path):
    in_path = tmp_path / "report_src.xlsx"
    report_path = tmp_path / "xlsx_report.html"
    _write_xlsx(
        in_path,
        {
            "Sheet1": [
                ["<script>alert(1)</script>", "amount"],
                ["Ana", "₹1,200"],
            ]
        },
    )
    rc = cli_main([str(in_path), "--report", str(report_path)])
    assert rc == EXIT_FINDINGS
    html = report_path.read_text(encoding="utf-8")
    assert "EXCEL" in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_xlsx_corrupted_and_empty_workbook_errors(tmp_path, capsys):
    corrupt = tmp_path / "corrupt.xlsx"
    corrupt.write_bytes(b"not a valid zip or xlsx")
    with pytest.raises(CsvDoctorError, match="Could not read"):
        load_file(corrupt)
    assert cli_main([str(corrupt)]) == EXIT_ERROR
    assert "error:" in capsys.readouterr().err

    empty_wb = tmp_path / "empty_sheet.xlsx"
    _write_xlsx(empty_wb, {"Blank": []})
    with pytest.raises(CsvDoctorError, match="first sheet is empty"):
        load_file(empty_wb)


def test_xlsx_to_csv_cross_format_output(tmp_path):
    in_path = tmp_path / "input.xlsx"
    out_csv = tmp_path / "converted.csv"
    _write_xlsx(
        in_path,
        {
            "Sheet1": [
                ["id", "amount"],
                ["00045", "₹99,99,99,99,99,99,999.99"],
            ]
        },
    )
    rc = cli_main([str(in_path), "--fix", "-o", str(out_csv)])
    assert rc == EXIT_FINDINGS
    assert out_csv.read_text(encoding="utf-8").splitlines() == [
        "id,amount",
        "00045,999999999999999.99",
    ]


def test_xlsx_no_header_preserves_leading_zeros_and_high_precision_decimals(tmp_path):
    in_path = tmp_path / "nohdr_precision.xlsx"
    out_path = tmp_path / "nohdr_precision_clean.xlsx"
    _write_xlsx(
        in_path,
        {
            "Sheet1": [
                ["00045", "9999999999999999.99", "100"],
                ["00046", "-123456789012345678.98765", "200"],
            ]
        },
    )
    loaded = load_file(in_path)
    assert loaded.raw_header == ["00045", "9999999999999999.99", "100"]

    rc = cli_main([str(in_path), "--no-header", "--fix", "-o", str(out_path)])
    assert rc in (0, EXIT_FINDINGS)

    rows = _read_xlsx_rows(out_path)
    assert rows == [
        ["column_1", "column_2", "column_3"],
        ["00045", "9999999999999999.99", 100],
        ["00046", "-123456789012345678.98765", 200],
    ]


def _prepare_xls_input(monkeypatch, xls_path, rows: list[list[object]]) -> None:
    import pandas as pd

    xls_path.write_bytes(b"legacy-xls-fixture")

    class _FakeExcelFile:
        def __init__(self, path, *args, **kwargs):
            self.path = path
            self.sheet_names = ["Sheet1"]

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    orig_excel_file = pd.ExcelFile
    orig_read_excel = pd.read_excel

    def fake_excel_file(path, *args, **kwargs):
        if str(path).lower().endswith(".xls"):
            return _FakeExcelFile(path)
        return orig_excel_file(path, *args, **kwargs)

    def fake_read_excel(io, *args, **kwargs):
        if isinstance(io, _FakeExcelFile):
            return pd.DataFrame(rows, dtype=str)
        return orig_read_excel(io, *args, **kwargs)

    monkeypatch.setattr(pd, "ExcelFile", fake_excel_file)
    monkeypatch.setattr(pd, "read_excel", fake_read_excel)


def test_xls_default_output_writes_valid_xlsx_and_explicit_xlsx_csv_outputs(tmp_path, monkeypatch, capsys):
    xls_path = tmp_path / "legacy.xls"
    _prepare_xls_input(
        monkeypatch,
        xls_path,
        [
            ["customer_id", "amount", "active"],
            ["00045", "₹1,250.50", "Yes"],
            ["00046", "2500", "no"],
        ],
    )

    rc_default = cli_main([str(xls_path), "--fix"])
    out_default_stdout = capsys.readouterr().out
    assert rc_default == EXIT_FINDINGS
    default_xlsx = tmp_path / "legacy.clean.xlsx"
    assert default_xlsx.exists()
    assert not (tmp_path / "legacy.clean.xls").exists()
    assert "legacy.clean.xlsx" in out_default_stdout
    assert _read_xlsx_rows(default_xlsx) == [
        ["customer_id", "amount", "active"],
        ["00045", 1250.5, "True"],
        ["00046", 2500, "False"],
    ]

    explicit_xlsx = tmp_path / "output.xlsx"
    rc_xlsx = cli_main([str(xls_path), "--fix", "-o", str(explicit_xlsx)])
    assert rc_xlsx == EXIT_FINDINGS
    assert _read_xlsx_rows(explicit_xlsx) == [
        ["customer_id", "amount", "active"],
        ["00045", 1250.5, "True"],
        ["00046", 2500, "False"],
    ]

    explicit_csv = tmp_path / "output.csv"
    rc_csv = cli_main([str(xls_path), "--fix", "-o", str(explicit_csv)])
    assert rc_csv == EXIT_FINDINGS
    assert explicit_csv.read_text(encoding="utf-8").splitlines() == [
        "customer_id,amount,active",
        "00045,1250.5,True",
        "00046,2500.0,False",
    ]


def test_xls_explicit_output_path_returns_clear_error(tmp_path, monkeypatch, capsys):
    xls_path = tmp_path / "legacy.xls"
    _prepare_xls_input(
        monkeypatch,
        xls_path,
        [
            ["customer_id", "amount"],
            ["00045", "₹1,250.50"],
        ],
    )
    bad_out = tmp_path / "output.xls"
    rc = cli_main([str(xls_path), "--fix", "-o", str(bad_out)])
    err = capsys.readouterr().err
    assert rc == EXIT_ERROR
    assert not bad_out.exists()
    assert "error:" in err
    assert ".xls" in err
    assert ".xlsx" in err
    assert ".csv" in err
