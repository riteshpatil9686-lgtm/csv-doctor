"""Tests for reading files, delimiter detection and encoding fallback."""

import pytest

from conftest import FIXTURES
from csv_doctor.errors import CsvDoctorError
from csv_doctor.loader import detect_delimiter, detect_encoding, load_file, make_unique_names


def test_detects_comma_delimiter():
    loaded = load_file(FIXTURES / "messy_customers.csv")
    assert loaded.delimiter == ","


def test_detects_semicolon_delimiter():
    loaded = load_file(FIXTURES / "messy_sales.csv")
    assert loaded.delimiter == ";"
    assert loaded.header[0] == "order id"


def test_detects_tab_delimiter(tmp_path):
    path = tmp_path / "data.tsv"
    path.write_text("name\tage\nana\t31\nbob\t42\n", encoding="utf-8")
    loaded = load_file(path)
    assert loaded.delimiter == "\t"
    assert loaded.header == ["name", "age"]
    assert len(loaded.dataframe) == 2


def test_delimiter_override_wins():
    loaded = load_file(FIXTURES / "messy_sales.csv", delimiter="#")
    assert loaded.delimiter == "#"


def test_detect_delimiter_falls_back_to_comma():
    assert detect_delimiter("single column\njust text\n") == ","


def test_encoding_fallback_reads_latin1():
    loaded = load_file(FIXTURES / "messy_customers.csv")
    assert loaded.encoding in ("cp1252", "latin-1")
    names = loaded.dataframe["Customer Name"].tolist()
    assert any("Jos\u00e9" in name for name in names)
    assert any("Fran\u00e7ois" in name for name in names)


def test_encoding_detects_utf8(tmp_path):
    path = tmp_path / "utf8.csv"
    path.write_text("name\nJos\u00e9\n", encoding="utf-8")
    assert detect_encoding(path.read_bytes()) == "utf-8"


def test_encoding_detects_utf16(tmp_path):
    path = tmp_path / "utf16.csv"
    path.write_text("name,age\nana,31\n", encoding="utf-16")
    loaded = load_file(path)
    assert loaded.encoding == "utf-16"
    assert loaded.header == ["name", "age"]


def test_encoding_override(tmp_path):
    path = tmp_path / "latin.csv"
    path.write_bytes("name\nRen\u00e9\n".encode("latin-1"))
    loaded = load_file(path, encoding="latin-1")
    assert loaded.encoding == "latin-1"
    assert loaded.dataframe.iloc[0, 0] == "Ren\u00e9"


def test_bad_encoding_raises_friendly_error(tmp_path):
    path = tmp_path / "binary.csv"
    path.write_bytes(b"name\n\xff\xfe\x00\x00bad\n")
    with pytest.raises(CsvDoctorError, match="Could not read"):
        load_file(path, encoding="utf-8")


def test_unknown_encoding_name_raises_friendly_error():
    with pytest.raises(CsvDoctorError, match="Could not read"):
        load_file(FIXTURES / "messy_customers.csv", encoding="no-such-codec")


def test_ragged_thousands_separator_is_repaired():
    loaded = load_file(FIXTURES / "messy_customers.csv")
    first_row = loaded.dataframe.iloc[0].tolist()
    assert "$1,200" in first_row
    # the region value stays in the region column
    assert first_row[-1].strip() == "North"


def test_row_count_includes_blank_rows():
    loaded = load_file(FIXTURES / "messy_customers.csv")
    assert len(loaded.dataframe) == 10


def test_missing_file_raises():
    with pytest.raises(CsvDoctorError, match="File not found"):
        load_file(FIXTURES / "nope.csv")


def test_unsupported_extension_raises(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("hello")
    with pytest.raises(CsvDoctorError, match="Unsupported file type"):
        load_file(path)


def test_empty_file_raises(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_bytes(b"")
    with pytest.raises(CsvDoctorError, match="empty"):
        load_file(path)


def test_blank_lines_only_raises(tmp_path):
    path = tmp_path / "blank.csv"
    path.write_text("\n\n\n")
    with pytest.raises(CsvDoctorError, match="No data"):
        load_file(path)


def test_excel_roundtrip(tmp_path):
    import pandas as pd

    path = tmp_path / "book.xlsx"
    pd.DataFrame({"name": ["ana", "bob"], "age": [31, 42]}).to_excel(path, index=False)
    loaded = load_file(path)
    assert loaded.kind == "excel"
    assert loaded.header == ["name", "age"]
    assert loaded.dataframe["name"].tolist() == ["ana", "bob"]


def test_make_unique_names():
    names = [" id ", "id", "", "Unnamed: 5", "Name"]
    assert make_unique_names(names) == ["id", "id_2", "column_3", "column_4", "Name"]
