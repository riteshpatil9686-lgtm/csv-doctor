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


def test_short_and_long_malformed_rows_preserve_positions(tmp_path):
    path = tmp_path / "ragged.csv"
    path.write_text(
        "id,name,city\n001,Ana,Delhi\n002,Bob\n003,Cara,Pune,Extra1,Extra2\n",
        encoding="utf-8",
    )
    loaded = load_file(path)
    assert loaded.dataframe.shape == (3, 3)
    assert loaded.dataframe.iloc[1].tolist() == ["002", "Bob", ""]
    assert loaded.dataframe.iloc[2].tolist() == ["003", "Cara", "Pune"]
    assert loaded.malformed_rows == [
        (3, 3, 2, []),
        (4, 3, 5, ["Extra1", "Extra2"]),
    ]


def test_quoted_commas_and_embedded_newlines(tmp_path):
    path = tmp_path / "multiline.csv"
    path.write_text(
        'id,note,amount\n00045,"line1\nline2, with comma","₹1,25,000.50"\n00046,"ok",9999999999999999.99\n',
        encoding="utf-8",
    )
    loaded = load_file(path)
    assert loaded.malformed_rows == []
    assert loaded.dataframe.shape == (2, 3)
    assert loaded.dataframe.loc[0, "id"] == "00045"
    assert "line1" in loaded.dataframe.loc[0, "note"]
    assert "with comma" in loaded.dataframe.loc[0, "note"]
    assert loaded.dataframe.loc[0, "amount"] == "₹1,25,000.50"
    assert loaded.dataframe.loc[1, "amount"] == "9999999999999999.99"


def test_utf8_bom_pipe_delimiter_empty_and_unquoted_currency(tmp_path):
    bom_path = tmp_path / "bom_pipe.csv"
    bom_path.write_bytes(b"\xef\xbb\xbfid|city|amount\n007||1250\n008|Delhi|\n")
    loaded_bom = load_file(bom_path)
    assert loaded_bom.delimiter == "|"
    assert loaded_bom.raw_header == ["id", "city", "amount"]
    assert loaded_bom.dataframe.iloc[0].tolist() == ["007", "", "1250"]
    assert loaded_bom.dataframe.iloc[1].tolist() == ["008", "Delhi", ""]

    unquoted_path = tmp_path / "unquoted.csv"
    unquoted_path.write_text("id,name,amount,region\n1,Bob,$1,200,West\n2,Ana,₹1,200,East\n", encoding="utf-8")
    loaded_uq = load_file(unquoted_path)
    assert loaded_uq.malformed_rows == []
    assert loaded_uq.dataframe.iloc[0].tolist() == ["1", "Bob", "$1,200", "West"]
    assert loaded_uq.dataframe.iloc[1].tolist() == ["2", "Ana", "₹1,200", "East"]


def test_streaming_encoding_handles_multibyte_boundary(tmp_path):
    # Place a 3-byte UTF-8 character ('₹') spanning the 1 MiB chunk boundary.
    path = tmp_path / "chunk_boundary.csv"
    row = b"123456789\n"
    header = b"col\n"
    repeats = (1024 * 1024 - len(header) - 1) // len(row)
    pad_len = (1024 * 1024 - len(header) - 1) - repeats * len(row)
    prefix = header + (row * repeats) + (b"a" * pad_len)
    path.write_bytes(prefix + "₹100\n".encode("utf-8"))
    loaded = load_file(path)
    assert loaded.encoding == "utf-8"
    assert loaded.dataframe.iloc[-1, 0].endswith("₹100")
