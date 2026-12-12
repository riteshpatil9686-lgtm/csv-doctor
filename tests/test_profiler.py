"""Tests for the checks that make up the analysis report."""

import pandas as pd

from conftest import FIXTURES
from csv_doctor.fixer import apply_fixes
from csv_doctor.loader import load_file
from csv_doctor.profiler import cell_type, profile_frame


def profile_fixture(name: str):
    loaded = load_file(FIXTURES / name)
    return loaded, profile_frame(loaded.dataframe, loaded)


def codes(profile) -> set[str]:
    return {issue.code for issue in profile.issues}


def issue_for(profile, code: str, column: str | None = None):
    matches = [issue for issue in profile.issues if issue.code == code and (column is None or issue.column == column)]
    assert matches, f"no {code} issue for column {column}: {[i.code + ':' + str(i.column) for i in profile.issues]}"
    return matches[0]


def test_basic_counts():
    _, profile = profile_fixture("messy_customers.csv")
    assert profile.rows == 10
    assert profile.columns == 7
    assert profile.header[0] == "customer id"


def test_whitespace_detection():
    _, profile = profile_fixture("messy_customers.csv")
    issue = issue_for(profile, "whitespace", "Customer Name")
    assert issue.count >= 2
    assert any(value.startswith(" ") for value in issue.examples)


def test_duplicate_rows_detected_with_fixes_applied():
    frame = pd.DataFrame({
        "id": ["1", "2", "1"],
        "name": ["ana", "bob", "ana"],
    })
    loaded = _fake_loaded(frame)
    profile = profile_frame(frame, loaded)
    log = apply_fixes(loaded.dataframe, profile, loaded.raw_header)
    assert profile.duplicate_rows == 1
    assert issue_for(profile, "duplicate_rows").fixable
    assert "removed duplicate rows" in {entry.name for entry in log.entries}


def test_duplicate_rows_detected_without_whitespace_fixes():
    frame = pd.DataFrame({
        "id": ["1", "2", "1"],
        "name": ["ana", "bob", "ana"],
    })
    loaded = _fake_loaded(frame)
    profile = profile_frame(frame, loaded)
    assert profile.duplicate_rows == 1
    assert issue_for(profile, "duplicate_rows").count == 1


def test_empty_rows_and_columns_detected(tmp_path):
    path = tmp_path / "gaps.csv"
    path.write_text("a,b,c\n1,2,\n,,\n3,4,\n", encoding="utf-8")
    loaded = load_file(path)
    profile = profile_frame(loaded.dataframe, loaded)
    assert profile.empty_rows == 1
    assert profile.empty_columns == ["c"]
    assert "empty_rows" in codes(profile) and "empty_columns" in codes(profile)


def test_mixed_type_detection():
    _, profile = profile_fixture("messy_sales.csv")
    issue = issue_for(profile, "mixed_types", "Units")
    assert len(issue.examples) <= 5
    assert any("abc" in example for example in issue.examples)


def test_mixed_type_examples_are_capped_at_five():
    frame = pd.DataFrame({"v": ["1", "2", "3", "4", "5", "6", "7", "8", "a", "b", "c"]})
    profile = profile_frame(frame, _fake_loaded(frame))
    issue = issue_for(profile, "mixed_types", "v")
    assert len(issue.examples) <= 5


def test_date_format_detection():
    _, profile = profile_fixture("messy_dates.csv")
    issue = issue_for(profile, "date_formats", "date")
    assert issue.count >= 2
    assert any("Jan 3 2024" in example for example in issue.examples)


def test_numbers_stored_as_text_detection():
    _, profile = profile_fixture("messy_customers.csv")
    issue = issue_for(profile, "numbers_as_text", "Revenue")
    assert "$1,200" in issue.examples


def test_percent_and_currency_detection():
    _, profile = profile_fixture("messy_sales.csv")
    issue = issue_for(profile, "numbers_as_text", "Unit Price")
    assert any("$" in example or "%" in example for example in issue.examples)


def test_messy_headers_detected():
    _, profile = profile_fixture("messy_customers.csv")
    assert "header_whitespace" in codes(profile)
    assert "header_messy" in codes(profile)
    issue = issue_for(profile, "header_whitespace")
    assert "  customer id " in issue.examples


def test_duplicate_headers_detected(tmp_path):
    path = tmp_path / "dupes.csv"
    path.write_text("name,Name,age\nana,ana,3\n", encoding="utf-8")
    loaded = load_file(path)
    profile = profile_frame(loaded.dataframe, loaded)
    assert "header_duplicate" in codes(profile)


def test_missing_values_reported():
    _, profile = profile_fixture("messy_sales.csv")
    issue = issue_for(profile, "missing_values", "Units")
    assert issue.count >= 1
    assert not issue.fixable


def test_cell_type_classification():
    assert cell_type("42") == "int"
    assert cell_type("3.5") == "float"
    assert cell_type("2024-01-03") == "date"
    assert cell_type("yes") == "boolean"
    assert cell_type("$45") == "string"
    assert cell_type("hello") == "string"
    assert cell_type("") == "empty"


def test_clean_file_has_no_warnings(tmp_path):
    path = tmp_path / "clean.csv"
    path.write_text("id,name,active\n1,ana,True\n2,bob,False\n", encoding="utf-8")
    loaded = load_file(path)
    profile = profile_frame(loaded.dataframe, loaded)
    assert profile.warning_count == 0


def _fake_loaded(frame: pd.DataFrame):
    from pathlib import Path

    from csv_doctor.loader import LoadedFile

    return LoadedFile(
        path=Path("memory.csv"),
        dataframe=frame,
        kind="csv",
        encoding="utf-8",
        delimiter=",",
        header=list(frame.columns),
        raw_header=list(frame.columns),
        has_real_header=True,
    )


def _profile_csv(tmp_path, text: str):
    path = tmp_path / "x.csv"
    path.write_text(text, encoding="utf-8")
    loaded = load_file(path)
    return loaded, profile_frame(loaded.dataframe, loaded)


def test_invalid_slash_date_explained(tmp_path):
    loaded, profile = _profile_csv(tmp_path, "d\n01/15/2024\n15/01/2024\n")
    issue = issue_for(profile, "date_unparsed", "d")
    assert issue.count == 1
    assert "Month 15 is invalid" in issue.examples[0]
    assert issue.fixable is False
    # the value is preserved, not rewritten
    assert loaded.dataframe["d"].tolist() == ["01/15/2024", "15/01/2024"]


def test_ambiguous_date_is_not_reported_as_parsed(tmp_path):
    # 03/04/2024 is valid DD/MM/YYYY, so it must not be flagged as unparsed
    _, profile = _profile_csv(tmp_path, "d\n03/04/2024\n01/15/2024\n")
    issue = issue_for(profile, "date_unparsed", "d")
    assert issue.count == 1
    assert "03/04/2024" not in issue.examples[0]


def test_valid_iso_date_is_not_flagged(tmp_path):
    _, profile = _profile_csv(tmp_path, "d\n2024-01-03\n2024-02-01\n")
    assert "date_unparsed" not in codes(profile)


def test_non_date_text_is_not_reported_as_bad_date(tmp_path):
    _, profile = _profile_csv(tmp_path, "d\n2024-01-03\nnot a date\n")
    assert "date_unparsed" not in codes(profile)


def test_malformed_row_with_extra_fields(tmp_path):
    loaded, profile = _profile_csv(tmp_path, "a,b,c\n1,2,3\n4,5,6,7\n")
    issue = issue_for(profile, "row_field_count")
    assert issue.count == 1
    assert issue.fixable is False
    assert loaded.malformed_rows[0][0] == 3   # header is line 1, so third line is 3
    assert loaded.malformed_rows[0][3] == ["7"]


def test_malformed_row_with_missing_fields(tmp_path):
    loaded, profile = _profile_csv(tmp_path, "a,b,c\n1,2,3\n4,5\n")
    issue = issue_for(profile, "row_field_count")
    assert issue.count == 1
    line_number, expected, actual, overflow = loaded.malformed_rows[0]
    assert (line_number, expected, actual, overflow) == (3, 3, 2, [])
    assert "expected 3 field(s), found 2" in issue.examples[0]


def test_thousands_separator_row_is_not_malformed(tmp_path):
    # "$1,200" in a middle column is rejoined, so it is not malformed.
    loaded, _ = _profile_csv(tmp_path, "a,b,c,d\n1,2,$1,200,4\n")
    assert loaded.malformed_rows == []


def test_unrepairable_overflow_is_reported(tmp_path):
    # In the last column there is nothing to rejoin onto, so it stays flagged.
    loaded, _ = _profile_csv(tmp_path, "a,b,c\n1,2,$1,200\n")
    assert [(row[0], row[2]) for row in loaded.malformed_rows] == [(2, 4)]


def test_malformed_row_line_numbers_start_at_1_for_header(tmp_path):
    loaded, _ = _profile_csv(tmp_path, "a,b\n1,2\n\n3,4,5\n")
    assert [row[0] for row in loaded.malformed_rows] == [4]


def test_malformed_and_date_issues_render_in_terminal_and_html(tmp_path):
    from csv_doctor.report import render_html, render_terminal

    loaded, profile = _profile_csv(tmp_path, "a,d\n1,01/15/2024\n2,x,3\n")
    terminal = render_terminal(profile, loaded)
    html = render_html(profile, loaded)
    for needle in ("could not be parsed", "field count", "line 3"):
        assert needle in terminal, needle
        assert needle in html, needle
