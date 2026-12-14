"""Tests for the value recognizers shared by the profiler and the fixer."""

from datetime import date

from csv_doctor.values import (
    boolean_value,
    date_reject_reason,
    infer_hyphen_date_order,
    is_null,
    parse_number,
    parse_text_date,
    to_iso_date,
)


def test_parse_number_plain():
    number = parse_number("42")
    assert (number.value, number.kind) == (42.0, "plain")


def test_parse_number_thousands():
    number = parse_number("1,200")
    assert (number.value, number.kind) == (1200.0, "thousands")


def test_parse_number_currency_symbol():
    number = parse_number("$45")
    assert (number.value, number.kind, number.prefix) == (45.0, "currency", "$")


def test_parse_number_currency_code():
    number = parse_number("12 EUR")
    assert (number.value, number.suffix) == (12.0, " EUR")


def test_parse_number_percent():
    number = parse_number("12%")
    assert (number.value, number.suffix) == (12.0, "%")


def test_parse_number_rejects_text():
    assert parse_number("abc") is None
    assert parse_number("") is None
    assert parse_number("$") is None


def test_boolean_values():
    assert boolean_value("Yes") is True
    assert boolean_value("TRUE") is True
    assert boolean_value("1") is True
    assert boolean_value("n") is False
    assert boolean_value("0") is False
    assert boolean_value("maybe") is None


def test_null_tokens():
    assert is_null("")
    assert is_null("  N/A ")
    assert is_null(None)
    assert not is_null("0")


def test_parse_text_date_styles():
    assert parse_text_date("2024-02-01") == (date(2024, 2, 1), "iso")
    assert parse_text_date("01/02/2024") == (date(2024, 2, 1), "dmy-slash")
    assert parse_text_date("Jan 3 2024") == (date(2024, 1, 3), "month-name-first")
    assert parse_text_date("3 Jan 2024") == (date(2024, 1, 3), "dmy-month-name")
    assert parse_text_date("Feb 1, 2024") == (date(2024, 2, 1), "month-name-first")


def test_parse_text_date_rejects_invalid():
    assert parse_text_date("13/45/2024") is None
    assert parse_text_date("n/a") is None


def test_to_iso_date():
    assert to_iso_date("01/02/2024") == "2024-02-01"
    assert to_iso_date("Jan 3 2024") == "2024-01-03"
    assert to_iso_date("not a date") is None


def test_date_reject_reason_explains_bad_month():
    assert date_reject_reason("01/15/2024") == "Could not parse using DD/MM/YYYY. Month 15 is invalid."
    assert date_reject_reason("13/45/2024") == "Could not parse using DD/MM/YYYY. Month 45 is invalid."


def test_date_reject_reason_explains_bad_day():
    assert date_reject_reason("31/02/2024") == "Could not parse using DD/MM/YYYY. Day 31 is not valid in month 2."


def test_date_reject_reason_silent_for_valid_and_non_dates():
    assert date_reject_reason("15/01/2024") is None
    assert date_reject_reason("2024-02-31") is None  # not date-shaped under this rule
    assert date_reject_reason("not a date") is None


def test_convention_is_not_widened_by_the_explanation():
    # we explain the rejection; we do not retry mm/dd/yyyy
    assert parse_text_date("01/15/2024") is None


def test_standalone_hyphen_dates_stay_conservative():
    # Standalone parse_text_date preserves existing behavior without column evidence.
    assert parse_text_date("10-05-2022") is None
    assert parse_text_date("27-01-2021") is None
    assert date_reject_reason("10-05-2022") is None


def test_infer_hyphen_date_order_and_validation():
    assert infer_hyphen_date_order(["27-01-2021", "10-05-2022"]) == "dmy"
    assert infer_hyphen_date_order(["01-15-2024", "10-05-2022"]) == "mdy"
    assert infer_hyphen_date_order(["10-05-2022", "02-07-2021"]) == "unknown"
    assert infer_hyphen_date_order(["27-01-2021", "01-15-2024"]) == "conflict"

    assert parse_text_date("10-05-2022", hyphen_order="dmy") == (date(2022, 5, 10), "dmy-hyphen")
    assert parse_text_date("10-05-2022", hyphen_order="mdy") == (date(2022, 10, 5), "mdy-hyphen")
    assert parse_text_date("31-02-2024", hyphen_order="dmy") is None
    assert "Day 31" in (date_reject_reason("31-02-2024", hyphen_order="dmy") or "")
