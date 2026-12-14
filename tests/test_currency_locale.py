"""Parametrized regression tests for currency-agnostic and locale-aware normalization."""

from __future__ import annotations

import pandas as pd
import pytest

from csv_doctor.cli import main as cli_main
from csv_doctor.fixer import apply_fixes
from csv_doctor.profiler import profile_frame
from csv_doctor.values import analyze_number, infer_column_number_convention, parse_number, to_python_number

from test_profiler import _fake_loaded


def _run_profile_and_fix(frame: pd.DataFrame, locale: str = "auto"):
    loaded = _fake_loaded(frame)
    profile = profile_frame(frame, loaded, locale=locale)
    log = apply_fixes(frame, profile, loaded.raw_header, locale=locale)
    return profile, log


@pytest.mark.parametrize(
    ("raw", "expected_value", "expected_currency", "expected_ambiguous"),
    [
        # USD
        ("$1,250.50", 1250.5, "$", True),
        ("$ 1,250.50", 1250.5, "$", True),
        ("-$1,250.50", -1250.5, "$", True),
        ("$-1,250.50", -1250.5, "$", True),
        ("($1,250.50)", -1250.5, "$", True),
        ("US$ 1,250.50", 1250.5, "USD", False),
        ("USD 1,250.50", 1250.5, "USD", False),
        ("1,250.50 USD", 1250.5, "USD", False),
        ("-USD 500", -500, "USD", False),
        ("(1,250.50 USD)", -1250.5, "USD", False),
        # INR
        ("₹1,250.50", 1250.5, "INR", False),
        ("₹ 1,25,000.50", 125000.5, "INR", False),
        ("-₹500", -500, "INR", False),
        ("₹ -500", -500, "INR", False),
        ("(₹1,25,000)", -125000, "INR", False),
        ("INR 1,25,000.75", 125000.75, "INR", False),
        ("1,25,000 INR", 125000, "INR", False),
        ("1250 ₹", 1250, "INR", False),
        # EUR
        ("€1.250,50", 1250.5, "EUR", False),
        ("1.250,50 €", 1250.5, "EUR", False),
        ("-€ 1.250,50", -1250.5, "EUR", False),
        ("(1.250,50 €)", -1250.5, "EUR", False),
        ("EUR 1.250,50", 1250.5, "EUR", False),
        ("1.250,50 EUR", 1250.5, "EUR", False),
        # GBP
        ("£1,250.50", 1250.5, "GBP", False),
        ("-£99.99", -99.99, "GBP", False),
        ("(£450.00)", -450, "GBP", False),
        ("GBP 1,250.50", 1250.5, "GBP", False),
        ("1,250.50 GBP", 1250.5, "GBP", False),
        # JPY (¥ is ambiguous between JPY and CNY)
        ("¥1,250", 1250, "¥", True),
        ("-¥500", -500, "¥", True),
        ("(¥10,000)", -10000, "¥", True),
        ("JPY 1,250", 1250, "JPY", False),
        ("1,250 JPY", 1250, "JPY", False),
        # CHF
        ("CHF 1'250.50", 1250.5, "CHF", False),
        ("1'250.50 CHF", 1250.5, "CHF", False),
        ("-CHF 500", -500, "CHF", False),
        ("(CHF 1'250.50)", -1250.5, "CHF", False),
        # CAD
        ("C$1,250.50", 1250.5, "CAD", False),
        ("-C$ 50", -50, "CAD", False),
        ("(C$200.00)", -200, "CAD", False),
        ("CAD 1,250.50", 1250.5, "CAD", False),
        ("1,250.50 CAD", 1250.5, "CAD", False),
        # AUD
        ("A$1,250.50", 1250.5, "AUD", False),
        ("-A$ 50", -50, "AUD", False),
        ("(A$200.00)", -200, "AUD", False),
        ("AUD 1,250.50", 1250.5, "AUD", False),
        ("1,250.50 AUD", 1250.5, "AUD", False),
    ],
)
def test_supported_currencies_and_negatives(raw, expected_value, expected_currency, expected_ambiguous):
    parsed = parse_number(raw)
    assert parsed is not None
    assert parsed.kind == "currency"
    assert to_python_number(parsed) == expected_value
    assert parsed.currency == expected_currency
    assert parsed.currency_ambiguous is expected_ambiguous


@pytest.mark.parametrize(
    ("raw", "locale", "expected"),
    [
        ("1,250.50", None, 1250.5),
        ("1.250,50", None, 1250.5),
        ("1 250,50", None, 1250.5),
        ("1\u00a0250,50", None, 1250.5),
        ("1'250.50", None, 1250.5),
        ("1250", None, 1250),
        ("1,250", "en_US", 1250),
        ("1,250", "de_DE", 1.25),
        ("1.250", "de_DE", 1250),
        ("1.250", "en_US", 1.25),
        ("12,34,567.89", "en_IN", 1234567.89),
    ],
)
def test_locale_number_formats(raw, locale, expected):
    parsed = parse_number(raw, locale=locale)
    assert parsed is not None
    assert to_python_number(parsed) == expected


@pytest.mark.parametrize(
    "invalid",
    [
        "",
        "N/A",
        "$",
        "₹",
        "EUR",
        "$100%",
        "(-100)",
        "-(100)",
        "--100",
        "100 kg",
        "12 items",
        "$100$",
        "USD EUR 100",
        "abc",
    ],
)
def test_invalid_values_are_rejected(invalid):
    assert parse_number(invalid) is None


def test_ambiguous_dot_three_digits_without_evidence_is_not_guessed():
    assert parse_number("1.250") is None
    analysis = analyze_number("1.250", convention="unknown")
    assert analysis.status == "ambiguous"

    frame = pd.DataFrame({"amount": ["1.250", "2.500"]})
    profile, log = _run_profile_and_fix(frame)
    issue_codes = {issue.code for issue in profile.issues}
    assert "ambiguous_numbers" in issue_codes
    assert log.dataframe["amount"].tolist() == ["1.250", "2.500"]
    assert any("ambiguous number(s) preserved" in item for item in log.skipped)


def test_column_evidence_resolves_eu_dot_thousands():
    frame = pd.DataFrame({"amount": ["1.250,50", "1.250", "€ 2.500,00"]})
    assert infer_column_number_convention(frame["amount"].tolist()) == "comma_decimal"
    profile, log = _run_profile_and_fix(frame)
    assert "ambiguous_numbers" not in {issue.code for issue in profile.issues}
    assert log.dataframe["amount"].tolist() == [1250.5, 1250, 2500]


def test_conflicting_locale_column_reports_ambiguity_and_preserves_ambiguous_cells():
    frame = pd.DataFrame({"amount": ["1,250.50", "1.250,50", "1,250", "1.250"]})
    assert infer_column_number_convention(frame["amount"].tolist()) == "conflict"
    profile, log = _run_profile_and_fix(frame)
    assert "ambiguous_numbers" in {issue.code for issue in profile.issues}
    # Individually unambiguous values normalize, while conflicting 1,250 / 1.250 stay untouched.
    assert log.dataframe["amount"].tolist() == [1250.5, 1250.5, "1,250", "1.250"]


def test_mixed_currency_column_flagged_and_normalized():
    frame = pd.DataFrame({"price": ["$100.50", "₹2,500", "50 EUR", "¥1,000"]})
    profile, log = _run_profile_and_fix(frame)
    issue_codes = {issue.code for issue in profile.issues}
    assert "mixed_currencies" in issue_codes
    assert "numbers_as_text" in issue_codes
    assert log.dataframe["price"].tolist() == [100.5, 2500, 50, 1000]


def test_precision_large_values_missing_and_identifiers_preserved():
    frame = pd.DataFrame(
        {
            "customer_id": ["007", "000123", "999"],
            "zip_code": ["01234", "560001", ""],
            "amount": ["₹12,34,56,789.75", "0.0001", "N/A"],
            "rate": ["12.5%", "0%", ""],
        }
    )
    _, log = _run_profile_and_fix(frame)
    assert log.dataframe["customer_id"].tolist() == ["007", "000123", "999"]
    assert log.dataframe["zip_code"].tolist() == ["01234", "560001", ""]
    assert log.dataframe["amount"].tolist() == [123456789.75, 0.0001, "N/A"]
    assert log.dataframe["rate"].tolist() == [0.125, 0, ""]


def test_cli_locale_flag_and_invalid_locale(tmp_path, capsys):
    csv_path = tmp_path / "eu.csv"
    csv_path.write_text("item,price\nA,1.250\nB,2.500\n", encoding="utf-8")
    out_path = tmp_path / "eu_clean.csv"

    exit_code = cli_main([str(csv_path), "--fix", "--locale", "de_DE", "-o", str(out_path)])
    assert exit_code == 1
    assert out_path.read_text(encoding="utf-8").splitlines() == ["item,price", "A,1250", "B,2500"]

    bad_code = cli_main([str(csv_path), "--locale", "xx_YY"])
    assert bad_code == 2
    assert "error:" in capsys.readouterr().err


@pytest.mark.parametrize(
    "header",
    [
        "order_number",
        "invoice_number",
        "reference_number",
        "tracking_number",
        "customer_id",
        "zip_code",
        "phone",
        "SKU",
    ],
)
def test_identifier_columns_preserve_leading_zeros(header):
    frame = pd.DataFrame({header: ["00045", "007", "01234"], "quantity": ["0", "5", "12"]})
    _, log = _run_profile_and_fix(frame)
    assert log.dataframe[header].tolist() == ["00045", "007", "01234"]
    assert log.dataframe["quantity"].tolist() == [0, 5, 12]


def test_leading_zero_digit_strings_preserved_in_non_id_columns():
    frame = pd.DataFrame({"tag": ["00045", "007", "0"], "qty": ["0", "10", "25"]})
    _, log = _run_profile_and_fix(frame)
    assert log.dataframe["tag"].tolist() == ["00045", "007", 0]
    assert log.dataframe["qty"].tolist() == [0, 10, 25]


@pytest.mark.parametrize(
    ("raw", "expected_str"),
    [
        ("123456789012.34", "123456789012.34"),              # 14 sig digits
        ("1234567890123.45", "1234567890123.45"),            # 15 sig digits
        ("9999999999999999.99", "9999999999999999.99"),      # 18 sig digits
        ("₹99,99,99,99,99,99,999.99", "999999999999999.99"), # 17 sig digits (Indian)
        ("12345678901234567890.12345", "12345678901234567890.12345"),  # 25 sig digits
    ],
)
def test_high_precision_decimal_preservation(raw, expected_str, tmp_path):
    parsed = parse_number(raw)
    assert parsed is not None
    py_val = to_python_number(parsed)
    assert str(py_val) == expected_str

    csv_path = tmp_path / "precision.csv"
    out_path = tmp_path / "precision.clean.csv"
    csv_path.write_text(f'amount\n"{raw}"\n', encoding="utf-8")
    cli_main([str(csv_path), "--fix", "-o", str(out_path)])
    assert out_path.read_text(encoding="utf-8").splitlines() == ["amount", expected_str]


def test_xlsx_preserves_high_precision_decimals_without_rounding(tmp_path):
    import openpyxl

    in_xlsx = tmp_path / "precision.xlsx"
    out_xlsx = tmp_path / "precision.clean.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["record_id", "amount"])
    ws.append(["003", "9999999999999999.99"])
    ws.append(["004", "12345678901234567890.12345"])
    ws.append(["005", "₹99,99,99,99,99,99,999.99"])
    ws.append(["006", "-123456789012345678.98765"])
    wb.save(in_xlsx)

    cli_main([str(in_xlsx), "--fix", "-o", str(out_xlsx)])
    out_wb = openpyxl.load_workbook(out_xlsx, data_only=False, read_only=True)
    out_ws = out_wb.active
    rows = {str(r[0]): str(r[1]) for r in out_ws.iter_rows(min_row=2, values_only=True)}
    assert rows == {
        "003": "9999999999999999.99",
        "004": "12345678901234567890.12345",
        "005": "999999999999999.99",
        "006": "-123456789012345678.98765",
    }


def test_summarize_column_numbers_matches_per_cell_and_respects_cache_bound():
    from csv_doctor.values import MAX_COLUMN_CACHE, summarize_column_numbers

    # Exceed MAX_COLUMN_CACHE with unique values to verify bounded cache does not drop accuracy.
    unique_vals = [f"₹{i + 1:,}.50" for i in range(MAX_COLUMN_CACHE + 25)]
    formatted_count, examples, ambiguous, currencies = summarize_column_numbers(unique_vals)
    assert formatted_count == MAX_COLUMN_CACHE + 25
    assert len(examples) == 5
    assert ambiguous == []
    assert currencies == {"INR": MAX_COLUMN_CACHE + 25}


def test_profile_frame_vectorized_blanks_and_duplicate_positions():
    frame = pd.DataFrame(
        {
            "id": ["001", "  ", "002", "001", "N/A", "002"],
            "val": ["$10", "N/A", "₹20", " $10 ", " ", "₹20"],
        }
    )
    loaded = _fake_loaded(frame)
    profile = profile_frame(frame, loaded)
    assert profile.empty_rows == 2
    assert profile.duplicate_rows == 2
    assert profile.duplicate_positions == [3, 5]

