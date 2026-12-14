"""Tests for the safe fixes: headers, whitespace, duplicates, value cleanup."""

import pandas as pd

from csv_doctor.fixer import apply_fixes, snake_case, unique_headers
from csv_doctor.loader import make_unique_names
from csv_doctor.profiler import profile_frame

from test_profiler import _fake_loaded


def _fix(frame, **kwargs):
    loaded = _fake_loaded(frame)
    profile = profile_frame(frame, loaded)
    return loaded, profile, apply_fixes(frame, profile, loaded.raw_header, **kwargs)


def test_snake_case_handles_spaces_and_capitals():
    assert snake_case("Customer Name") == "customer_name"
    assert snake_case("  Signup Date ") == "signup_date"
    assert snake_case("order-id") == "order_id"


def test_unique_headers_suffix_repeats():
    # a_2 is already taken by the time the third "a" is seen, so it becomes a_2
    assert unique_headers(["a", "a", "b"]) == ["a", "a_2", "b"]


def test_snake_headers_renames_columns():
    frame = pd.DataFrame({"Customer Name": [" Ana "], "Email ": ["a@b.c"]})
    _, _, log = _fix(frame, snake_headers=True)
    assert list(log.dataframe.columns) == ["customer_name", "email"]


def test_whitespace_is_trimmed():
    frame = pd.DataFrame({"name": ["  Ana  ", "Bob"], "city": [" North ", "West"]})
    _, _, log = _fix(frame)
    assert log.dataframe["name"].tolist() == ["Ana", "Bob"]
    assert log.dataframe["city"].tolist() == ["North", "West"]


def test_empty_columns_and_rows_are_removed():
    frame = pd.DataFrame({"a": ["1", "", "3"], "blank": ["", "", ""]})
    _, _, log = _fix(frame)
    assert "blank" not in log.dataframe.columns
    assert len(log.dataframe) == 2


def test_duplicate_rows_removed_unless_kept():
    frame = pd.DataFrame({"a": ["1", "2", "1"], "b": ["x", "y", "x"]})
    _, _, log = _fix(frame)
    assert len(log.dataframe) == 2

    _, _, kept = _fix(frame, keep_duplicates=True)
    assert len(kept.dataframe) == 3
    assert "1 duplicate row(s) kept (--keep-duplicates)" in kept.skipped


def test_dates_become_iso():
    # the documented convention is dd/mm/yyyy for slash dates
    frame = pd.DataFrame({"signup_date": ["15/01/2024", "Jan 3 2024", "2024-02-01"]})
    _, _, log = _fix(frame)
    assert log.dataframe["signup_date"].tolist() == ["2024-01-15", "2024-01-03", "2024-02-01"]


def test_currency_and_percent_become_numbers():
    frame = pd.DataFrame({"revenue": ["$1,200", "450.00", "12%"]})
    _, _, log = _fix(frame)
    assert log.dataframe["revenue"].tolist() == [1200, 450.0, 0.12]


def test_id_columns_keep_leading_zeros():
    frame = pd.DataFrame({"customer id": ["007", "42"], "zip code": ["01234", "99999"]})
    _, _, log = _fix(frame)
    assert log.dataframe["customer id"].tolist() == ["007", "42"]
    assert log.dataframe["zip code"].tolist() == ["01234", "99999"]


def test_booleans_normalized_when_mostly_boolean():
    frame = pd.DataFrame({"active": ["Yes", "no", "TRUE", "N"]})
    _, _, log = _fix(frame)
    assert log.dataframe["active"].tolist() == ["True", "False", "True", "False"]


def test_fix_log_records_each_kind_of_fix():
    frame = pd.DataFrame({"name": ["  Ana "], "active": ["yes"]})
    _, _, log = _fix(frame)
    names = {entry.name for entry in log.entries}
    assert "trimmed whitespace in cells" in names
    assert log.fixes_applied == sum(entry.count for entry in log.entries)


def test_fix_returns_new_frame():
    frame = pd.DataFrame({"name": ["  Ana "]})
    loaded = _fake_loaded(frame)
    profile = profile_frame(frame, loaded)
    log = apply_fixes(frame, profile, loaded.raw_header)
    assert frame["name"].tolist() == ["  Ana "]
    assert log.dataframe["name"].tolist() == ["Ana"]


def test_make_unique_names_keeps_raw_header_intact():
    assert make_unique_names(["a ", "a", ""]) == ["a", "a_2", "column_3"]


def test_numeric_booleans_normalize_in_boolean_column():
    # "1"/"0" must not be converted to numbers before the boolean pass sees them.
    frame = pd.DataFrame({"active": ["Yes", "1", "no", "0", "Y"]})
    _, _, log = _fix(frame)
    assert log.dataframe["active"].tolist() == ["True", "True", "False", "False", "True"]


def test_numbers_survive_in_non_boolean_column():
    frame = pd.DataFrame({"revenue": ["$1,200", "0", "87.5", "1"]})
    _, _, log = _fix(frame)
    assert log.dataframe["revenue"].tolist() == [1200, 0, 87.5, 1]


def test_one_zero_stay_numeric_when_column_is_not_boolean():
    frame = pd.DataFrame({"score": ["1", "0", "7", "3"]})
    _, _, log = _fix(frame)
    assert log.dataframe["score"].tolist() == [1, 0, 7, 3]


def test_hyphen_dmy_column_with_mixed_formats_and_invalid_calendar_date():
    frame = pd.DataFrame(
        {"order_date": ["27-01-2021", "10-05-2022", "22/02/2021", "2021/02/09", "2021-01-14", "31-02-2024"]}
    )
    _, profile, log = _fix(frame)
    codes = {i.code: i for i in profile.issues}
    assert "date_formats" in codes and codes["date_formats"].fixable is True
    assert "date_unparsed" in codes and codes["date_unparsed"].fixable is False
    assert log.dataframe["order_date"].tolist() == [
        "2021-01-27",
        "2022-05-10",
        "2021-02-22",
        "2021-02-09",
        "2021-01-14",
        "31-02-2024",
    ]


def test_hyphen_mdy_column_is_not_misinterpreted_as_dmy():
    frame = pd.DataFrame({"order_date": ["01-15-2024", "10-05-2022"]})
    _, profile, log = _fix(frame)
    assert all(i.code != "date_unparsed" for i in profile.issues)
    assert log.dataframe["order_date"].tolist() == ["2024-01-15", "2022-10-05"]


def test_ambiguous_and_conflicting_hyphen_dates_are_preserved_and_flagged():
    amb = pd.DataFrame({"order_date": ["10-05-2022", "02-07-2021"]})
    _, prof_amb, log_amb = _fix(amb)
    assert any(i.code == "date_unparsed" and not i.fixable for i in prof_amb.issues)
    assert all(i.code not in ("date_formats", "date_not_iso") for i in prof_amb.issues)
    assert log_amb.dataframe["order_date"].tolist() == ["10-05-2022", "02-07-2021"]

    conf = pd.DataFrame({"order_date": ["27-01-2021", "01-15-2024", "10-05-2022"]})
    _, prof_conf, log_conf = _fix(conf)
    assert any(i.code == "date_unparsed" and not i.fixable for i in prof_conf.issues)
    assert all(i.code not in ("date_formats", "date_not_iso") for i in prof_conf.issues)
    assert log_conf.dataframe["order_date"].tolist() == ["27-01-2021", "01-15-2024", "10-05-2022"]
