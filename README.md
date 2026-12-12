# csv-doctor

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Diagnose and safely clean messy CSV, TSV and Excel files from your terminal.

csv-doctor profiles a file and tells you what is wrong with it: mixed types,
inconsistent date formats, numbers stored as text, stray whitespace, empty rows,
duplicate rows and missing values. When you ask for `--fix`, it applies only the
repairs that are unambiguous, writes a cleaned file, and leaves anything it
cannot be sure about untouched and still flagged.

## Contents

1. [The problem](#1-the-problem)
2. [Features](#2-features)
3. [Requirements](#3-requirements)
4. [Installation](#4-installation)
5. [Quick start](#5-quick-start)
6. [CLI reference](#6-cli-reference)
7. [Example output](#7-example-output)
8. [What `--fix` changes](#8-what---fix-changes)
9. [Safety model](#9-safety-model)
10. [Exit codes](#10-exit-codes)
11. [Python API](#11-python-api)
12. [Development](#12-development)

## 1. The problem

Spreadsheet exports are rarely clean. A single column can hold `2024-02-01`,
`Jan 3 2024` and `03/04/2024`; revenue can be `$1,200`, `450.00` and `0`
in the same column; headers arrive with trailing spaces; and a stray blank row
splits the table in half. Loading that into pandas gives you `object` columns
that silently break every downstream calculation.

csv-doctor finds those problems first, and fixes only the ones with a single
correct interpretation.

## 2. Features

- Detects the delimiter and text encoding automatically, for CSV, TSV, XLSX and XLS.
- Profiles every column: detected type, missing count, and how many distinct types are mixed in it.
- Reports issues with example offending values, sorted by severity (WARNING, then INFO).
- Splits rows with extra fields on thousands separators (`$1,200`), repairing the row instead of dropping it.
- `--fix` applies a documented, conservative set of repairs and writes a new file; it never edits in place.
- `--report` writes a single self-contained HTML file (inline CSS, no external assets or links).
- Fails with a one-line `error: ...` message and a non-zero exit code, never a traceback.

## 3. Requirements

- Python 3.10 or newer
- `pandas>=2.0` and `openpyxl>=3.1` (installed automatically)

## 4. Installation

Install from PyPI:

```console
$ pip install csv-doctor-toolkit
```

Or clone the repository and install from source in a virtual environment:

```console
$ git clone https://github.com/riteshpatil9686-lgtm/csv-doctor.git
$ cd csv-doctor
$ python -m venv .venv
$ .venv/Scripts/activate      # Windows; use "source .venv/bin/activate" on macOS/Linux
$ pip install -e .
```

For running the tests as well:

```console
$ pip install -e ".[dev]"
```

Verify the install:

```console
$ csv-doctor --version
csv-doctor 0.1.0
```

## 5. Quick start

Analyse a file without changing anything:

```console
$ csv-doctor examples/messy_customers.csv
```

Apply the safe fixes, and write both a cleaned file and an HTML report:

```console
$ csv-doctor examples/messy_customers.csv --fix --report report.html
```

The cleaned file goes to `messy_customers.clean.csv` next to the input unless
you pass `-o`. The exit code is `1` because the input still had findings worth
looking at (see [Exit codes](#10-exit-codes)).

## 6. CLI reference

```console
$ csv-doctor --help
usage: csv-doctor [-h] [--fix] [-o PATH] [--report PATH]
                  [--delimiter DELIMITER] [--encoding ENCODING] [--no-header]
                  [--snake-headers] [--keep-duplicates] [--version]
                  path

Profile a messy CSV, TSV or Excel file, and optionally fix the safe problems.

positional arguments:
  path                  file to inspect (.csv, .tsv, .xlsx, .xls)

options:
  -h, --help            show this help message and exit
  --fix                 apply the safe fixes and write a cleaned file
  -o, --output PATH     where to write the fixed file (default:
                        <name>.clean.<ext>)
  --report PATH         write a self-contained HTML report
  --delimiter DELIMITER
                        field separator to use instead of detecting it
  --encoding ENCODING   text encoding to use instead of detecting it
  --no-header           treat the first row as data
  --snake-headers       rename headers to snake_case when fixing
  --keep-duplicates     do not drop duplicate rows when fixing
  --version             show program's version number and exit
```

| Flag | Effect |
| --- | --- |
| `--fix` | Apply the safe fixes from section 8 and write a cleaned file. Without it, csv-doctor only reads. |
| `-o`, `--output` | Output path. Defaults to `<stem>.clean<suffix>` beside the input. |
| `--report` | Write a self-contained HTML report. Works with or without `--fix`. |
| `--delimiter` | Override detection, for example `--delimiter ';'`. |
| `--encoding` | Override detection, for example `--encoding cp1252`. |
| `--no-header` | Treat row 1 as data; columns become `column_1`, `column_2`, ... |
| `--snake-headers` | With `--fix`, also rename headers to snake_case. |
| `--keep-duplicates` | With `--fix`, keep exact duplicate rows instead of dropping them. |

## 7. Example output

The default mode is read-only analysis. Real output for
`examples/messy_customers.csv` (abridged after the first few issues of each kind):

```text
File:      examples\messy_customers.csv
Format:    CSV  encoding=cp1252  delimiter=','
Shape:     10 data rows x 7 columns
Missing:   6 cell(s) (8.6%)

Columns
------------------------------------------------------------------------
column                  type         missing   unique types
customer id             mixed              0              2
Customer Name           text               1              1
Email                   text               1              1
Signup Date             mixed              1              2
Active                  mixed              1              3
Revenue                 mixed              1              3
Region                  mixed              1              2

Issues (23)
------------------------------------------------------------------------
WARNING inconsistent date formats (dmy-slash, iso, month-name-first) [Signup Date]  (fixable with --fix)
        'Jan 3 2024 -> 2024-01-03'
        '03/04/2024 -> 2024-04-03'
        '04/02/2024 -> 2024-02-04'
WARNING 3 column header(s) have leading/trailing whitespace  (fixable with --fix)
        '  customer id '
        'Email '
        ' Region'
WARNING mixed types (boolean 7, int 1, string 1) [Active]
        '1 (int)'
        'Active (string)'
WARNING mixed types (string 8, float 1) [Region]
        '300.50 (float)'
WARNING mixed types (string 5, float 2, int 2) [Revenue]
        '450.00 (float)'
        '2 (int)'
        '0 (int)'
WARNING mixed types (string 5, date 4) [Signup Date]
        '2024-02-01 (date)'
        'Jan 3 2024 (date)'
        '03/04/2024 (date)'
WARNING mixed types (int 9, string 1) [customer id]
        'customer id (string)'
WARNING 4 text value(s) stored as text (thousands separators, currency or percent) [Revenue]  (fixable with --fix)
        '$1,200'
        '$1,200'
        '$1,200'
WARNING 1 value(s) have leading/trailing whitespace [Active]  (fixable with --fix)
        'N '
WARNING 5 value(s) have leading/trailing whitespace [Customer Name]  (fixable with --fix)
        '  Ana Maria Perez '
        'José Alvarez '
        ' Zoë François'
...
INFO    7 column header(s) are not clean snake_case (--snake-headers fixes this)
        '  customer id '
        'Customer Name'
        'Email '
INFO    1 missing value(s) (10%) [Active]
INFO    1 missing value(s) (10%) [Customer Name]
INFO    1 missing value(s) (10%) [Email]
INFO    1 missing value(s) (10%) [Region]
INFO    1 missing value(s) (10%) [Revenue]
INFO    1 missing value(s) (10%) [Signup Date]
```

Lines marked `(fixable with --fix)` are the ones section 8 can repair; everything
else is reported only.

Delimiter and encoding detection also work on messier input. This is the
semicolon-delimited, UTF-8 sales fixture:

```text
File:      tests\fixtures\messy_sales.csv
Format:    CSV  encoding=utf-8  delimiter=';'
Shape:     10 data rows x 10 columns
Missing:   25 cell(s) (25.0%)

Columns
------------------------------------------------------------------------
column                  type         missing   unique types
order id                integer            2              1
Order Date              mixed              1              2
Customer                text               2              1
Region                  text               2              1
Units                   mixed              3              2
Unit Price              mixed              2              2
Discount                text               2              1
Total                   mixed              3              2
Paid                    mixed              2              3
Notes                   text               6              1
```

Inconsistent dates are reported together with the ISO date each one maps to, so
you can see the interpretation before you trust it:

```text
WARNING inconsistent date formats (dmy-slash, iso, month-name-first) [Order Date]  (fixable with --fix)
        '01/06/2024 -> 2024-06-01'
        'Jan 7 2024 -> 2024-01-07'
        '01/09/2024 -> 2024-09-01'
```

## 8. What `--fix` changes

`--fix` applies this exact set of repairs, and nothing else. Each one has a
single correct result, so nothing is guessed:

| Repair | Example |
| --- | --- |
| Trim whitespace from headers | `'  customer id '` becomes `'customer id'` |
| Trim whitespace from cell values | `'  Ana Maria Perez '` becomes `Ana Maria Perez` |
| Convert formatted numbers to numbers | `$1,200` becomes `1200`, `450.00` becomes `450.0` |
| Convert numeric text to numbers | `' 2'` becomes `2` |
| Convert percent text to a fraction | `12%` becomes `0.12` |
| Normalize booleans to `True`/`False` | `Yes`, `no`, `Y`, `N`, `1`, `0` |
| Convert dates to ISO `YYYY-MM-DD` | `Jan 3 2024` becomes `2024-01-03` |
| Drop completely empty rows | a row of only separators is removed |
| Drop exact duplicate rows | identical rows, unless `--keep-duplicates` |
| Drop completely empty columns | a column with no values at all |
| Rename headers to snake_case | only with `--snake-headers` |

The `--fix` run on the same fixture reports what it did:

```text
Fixes applied (35)
------------------------------------------------------------------------
trimmed header whitespace         3
trimmed whitespace in cells       1 [customer id]
trimmed whitespace in cells       5 [Customer Name]
trimmed whitespace in cells       2 [Email]
trimmed whitespace in cells       1 [Active]
trimmed whitespace in cells       1 [Revenue]
trimmed whitespace in cells       2 [Region]
converted dates to ISO YYYY-MM-DD    3 [Signup Date]
normalized booleans to True/False    8 [Active]
converted formatted numbers to numbers    4 [Revenue]
converted numeric text to numbers    4 [Revenue]
converted numeric text to numbers    1 [Region]

Result:    10 rows x 7 columns

HTML report written to report.html
Cleaned file written to examples\messy_customers.clean.csv
```

Note what is *not* in that list: no row was dropped, because the input has no
exact duplicates (its repeated customers differ in `customer id`), and one row
that was deliberately malformed in the fixture, with an unquoted comma inside a
number, stays visibly wrong rather than being guessed at. csv-doctor reports it
as a mixed type instead. Line 4 of the cleaned file shows the result:

```csv
customer id,Customer Name,Email,Signup Date,Active,Revenue,Region
1,Ana Maria Perez,ana@example.com,01/15/2024,True,1200,North
2,José Alvarez,jose@example.com,2024-02-01,True,450,South
3,Zoë François,zoe@example.com,2024-01-03,True,2,300.5
```

## 9. Safety model

- **Read-only by default.** Without `--fix`, no file is written except with `--report`.
- **Never edits in place.** The output always goes to a new path.
- **Fixes are unambiguous only.** Whitespace, formatting and type conversions with one reading. No imputation, no fuzzy matching, no "best guess" dates.
- **Ambiguous stays flagged.** A value that does not parse is reported and left as-is.
- **Slash dates mean dd/mm/yyyy.** `03/04/2024` is 3 April 2024. `01/15/2024` has no valid day-first reading, so it is not converted and remains a string. Use ISO `YYYY-MM-DD` or month names for anything you want detected unambiguously.
- **Duplicates mean exact duplicates.** Rows that differ in any field, including an ID, are not duplicates.
- **ID-like columns are never turned into numbers.** Columns whose header matches id, ids, code, zip, postcode, phone, fax, account or sku keep their text so leading zeros survive.

## 10. Exit codes

| Code | Meaning |
| --- | --- |
| `0` | No issues found. |
| `1` | Issues were found (or fixes were applied). Exit `1` means "worth a look", not "crashed". |
| `2` | An error: the file is missing, unreadable, or the output could not be written. A one-line `error: ...` message goes to stderr. |

```console
$ csv-doctor missing.csv
error: File not found: missing.csv
$ echo $?
2
```

## 11. Python API

```python
from pathlib import Path

from csv_doctor.fixer import apply_fixes
from csv_doctor.loader import load_file
from csv_doctor.profiler import profile_frame
from csv_doctor.report import render_html, render_terminal

loaded = load_file(Path("examples/messy_customers.csv"))
profile = profile_frame(loaded.dataframe, loaded)

print(render_terminal(profile, loaded))

log = apply_fixes(loaded.dataframe, profile, loaded.raw_header)
Path("report.html").write_text(render_html(profile, loaded, log), encoding="utf-8")
log.dataframe.to_csv("cleaned.csv", index=False)
```

`log.dataframe` is the cleaned frame. `log.entries` holds one `FixEntry` per
repair, with its `name`, `count`, `column` and example values, and
`log.fixes_applied` is the total count. `apply_fixes` is exactly what the CLI
calls, so the API and `--fix` cannot disagree.

## 12. Development

```console
$ pip install -e ".[dev]"
$ python -m pytest tests/ -q
89 passed in 1.26s
```

Layout:

```text
src/csv_doctor/
  __init__.py    version
  __main__.py    python -m csv_doctor
  cli.py         argument parsing, exit codes, file writing
  loader.py      detection, row repair, encoding fallback
  values.py      value parsing: numbers, booleans, dates
  profiler.py    per-column types and issue detection
  fixer.py       the safe repairs
  report.py      terminal and HTML rendering
  errors.py      the CsvDoctorError hierarchy
tests/
  fixtures/      messy_customers.csv, messy_sales.csv, messy_dates.csv
examples/
  messy_customers.csv
  README_DEMO.md
```

Fixtures are deliberately malformed, including a few values no tool can repair
correctly. Tests assert that these stay flagged.

## License

MIT. See [LICENSE](LICENSE).
