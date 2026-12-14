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

- Detects delimiter and text encoding automatically for CSV and TSV, reads Excel `.xlsx` (and can read legacy `.xls` with optional packages).
- Profiles every column: detected type, missing count, and how many distinct types are mixed in it.
- Normalizes locale-aware numbers and currencies (`USD`/`$`/`US$`, `INR`/`₹`, `EUR`/`€`, `GBP`/`£`, `JPY`/`¥`, `CHF`, `CAD`/`C$`, `AUD`/`A$`, Indian `1,25,000.50`, European `1.250,50` / `1 250,50`, Swiss `1'250.50`, negative signs, and accounting parentheses) using column-level evidence or `--locale`.
- Reports issues with example offending values, sorted by severity (WARNING, then INFO), and flags mixed currencies or ambiguous date/number formats rather than guessing.
- Splits rows with extra fields on thousands separators (`$1,200`, `₹1,200`), repairing the row instead of dropping it.
- `--fix` applies a documented, conservative set of repairs and writes a new file; it never edits in place.
- `--report` writes a single self-contained HTML file (inline CSS, no external assets or links).
- Handles non-UTF-8 consoles (such as Windows `cp1252`) safely via lossless `\uXXXX` fallback and fails with a one-line `error: ...` message, never a traceback.

## 3. Requirements

- Python 3.10 or newer
- `pandas>=2.0` and `openpyxl>=3.1` (installed automatically for CSV, TSV, and `.xlsx`)
- Optional for reading legacy `.xls` spreadsheets: `xlrd>=2.0.1` (`pip install "csv-doctor-toolkit[excel-legacy]"`). Native `.xls` writing is not supported (`pandas>=2.0` removed `xlwt`); `--fix` writes `<name>.clean.xlsx` by default for `.xls` inputs, and explicit `-o <name>.xls` outputs are rejected with an error recommending `.xlsx` or `.csv`.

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
csv-doctor 0.1.1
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
                  [--snake-headers] [--keep-duplicates] [--locale LOCALE]
                  [--version]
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
  --locale LOCALE       number locale to use instead of auto-detecting (e.g.
                        en_US, en_IN, de_DE, fr_FR, de_CH)
  --version             show program's version number and exit
```

| Flag | Effect |
| --- | --- |
| `--fix` | Apply the safe fixes from section 8 and write a cleaned file. Without it, csv-doctor only reads. |
| `-o`, `--output` | Output path (`.csv`, `.tsv`, or `.xlsx`). Defaults to `<stem>.clean<suffix>` beside the input (or `<stem>.clean.xlsx` when the input is `.xls`); explicit `.xls` output paths fail with an error. |
| `--report` | Write a self-contained HTML report. Works with or without `--fix`. |
| `--delimiter` | Override detection, for example `--delimiter ';'`. |
| `--encoding` | Override detection, for example `--encoding cp1252`. |
| `--no-header` | Treat row 1 as data (including row 1 of Sheet 1 in Excel); columns become `column_1`, `column_2`, ... |
| `--snake-headers` | With `--fix`, also rename headers to snake_case. |
| `--keep-duplicates` | With `--fix`, keep exact duplicate rows instead of dropping them. |
| `--locale` | Number locale override (`auto`, `en_us`, `en_in`, `en_gb`, `de_ch`, `de_de`, `fr_fr`, `es_es`, `nl_nl`). |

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
| Convert formatted numbers and currencies | `$1,200` → `1200`, `₹1,25,000.50` → `125000.5`, `€1.250,50` → `1250.5`, `(CHF 1'250.50)` → `-1250.5` |
| Convert numeric text to numbers | `' 2'` becomes `2` (high-precision `>15`-digit values keep exact `Decimal`/text precision) |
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
- **Fixes are unambiguous only.** Whitespace, formatting and type conversions with one reading. No imputation, no fuzzy matching, no "best guess" dates or separators.
- **Ambiguous stays flagged.** A value that does not parse (such as `1.250` without locale/column evidence, conflicting separator conventions, or ambiguous hyphenated dates without column evidence) is reported and left as-is.
- **Dates and datetimes.** Slash dates mean `dd/mm/yyyy` (`03/04/2024` is 3 April 2024; `01/15/2024` has no valid day-first reading and stays a string). Hyphenated `NN-NN-YYYY` dates are inferred from unambiguous column-level `>12` evidence (`DD-MM-YYYY` or `MM-DD-YYYY`) and left untouched when ambiguous or conflicting. Non-midnight datetimes (e.g. `2024-05-03 14:30:15`) are preserved intact and never truncated to date-only.
- **Duplicates mean exact duplicates.** Rows that differ in any field, including an ID, are not duplicates.
- **ID-like columns and leading zeros survive.** Columns whose header matches `id`, `ids`, `code`, `zip`, `postcode`, `phone`, `fax`, `account`, `sku`, `number`, `no`, `num`, `ref`, `ssn`, `tin`, `ein`, `pin`, `iban`, `passport`, or `serial`—as well as digit-only strings with leading zeros (`00045`) in any column—keep their exact text.
- **High-precision decimals and Excel `.xlsx`/`.xls` limitations.** Values exceeding IEEE 754 `float64` precision (`>15` significant digits) are preserved using `Decimal` in CSV output and stored as exact text strings in `.xlsx` output so Excel does not round them. Excel loading reads Sheet 1 only (emitting a warning and `skipped` notice when additional sheets exist), treats row 1 of Sheet 1 as headers unless `--no-header` is passed, reads text cells without numeric coercion (`dtype=str`), preserves literal `N/A`/`NA`/`null`/`None` text separately from blank cells, reads cached formula values only, and does not preserve formulas, cell formatting, merged cells, or original worksheet names on `--fix`. Legacy `.xls` files are supported for reading only (via `xlrd>=2.0.1`); `--fix` defaults to `<stem>.clean.xlsx` for `.xls` inputs and rejects explicit `-o <name>.xls` paths.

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
213 passed
```

Layout:

```text
src/csv_doctor/
  __init__.py    version
  __main__.py    python -m csv_doctor
  cli.py         argument parsing, exit codes, safe console output, file writing
  loader.py      detection, streaming CSV scan, Excel loading, row repair
  values.py      value parsing: currencies, locales, booleans, dates, Decimal precision
  profiler.py    per-column types, column inference, and issue detection
  fixer.py       the safe repairs
  report.py      terminal and HTML rendering
  errors.py      the CsvDoctorError hierarchy
tests/
  fixtures/                messy_customers.csv, messy_sales.csv, messy_dates.csv
  test_cli.py              CLI flags, error codes, Unicode/cp1252 output
  test_currency_locale.py  currencies, locales, ambiguity, Decimal precision
  test_fixer.py            safe repairs, ID protection, hyphenated dates
  test_loader.py           encoding, delimiters, ragged/short rows, chunk boundaries
  test_profiler.py         type inference, issues, malformed rows
  test_values.py           cell-level recognizers and date conventions
  test_xlsx.py             XLSX loading, headers, --no-header, dates, multi-sheet, precision
examples/
  messy_customers.csv
  README_DEMO.md
```

Fixtures are deliberately malformed, including a few values no tool can repair
correctly. Tests assert that these stay flagged.

## License

MIT. See [LICENSE](LICENSE).
