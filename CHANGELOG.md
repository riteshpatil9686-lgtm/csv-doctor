# Changelog

All notable changes to `csv-doctor` (`csv-doctor-toolkit` on PyPI) are documented in this file.

## [0.1.1] - 2026-12-14

### Performance & Loading
- Added streaming encoding detection, single-pass `csv.reader` structural scanning, and a pandas `engine="c"` fast path in `loader.py`, keeping the Python-engine fallback and malformed/ragged-row repair intact.
- Optimized profiling and value parsing in `profiler.py` and `values.py` with precompiled regular expressions, string/integer fast paths, vectorized null/blank/duplicate detection, single-pass column numeric analysis, and bounded caches.

### Number, Currency & Date Parsing
- Added a shared locale-aware currency and number engine supporting `USD` (`$`, `US$`), `INR` (`₹`), `EUR` (`€`), `GBP` (`£`), `JPY` (`¥`), `CHF`, `CAD` (`C$`), and `AUD` (`A$`), Indian (`1,25,000.50`), European (`1.250,50`, `1 250,50`), and Swiss (`1'250.50`) grouping, negative signs, and accounting parentheses.
- Added the `--locale` CLI flag (`auto`, `en_us`, `en_in`, `en_gb`, `de_ch`, `de_de`, `fr_fr`, `es_es`, `nl_nl`) alongside column-level separator inference; ambiguous or conflicting formats remain flagged and untouched.
- Added column-level `DD-MM-YYYY` / `MM-DD-YYYY` order inference for hyphenated `NN-NN-YYYY` dates across profiling and `--fix` cleaning, preserving ambiguous or conflicting dates untouched.

### Data Integrity & Excel Safety
- Protected digit-only values with leading zeros (such as `00045`) across all columns and expanded `ID_HEADER_RE` identifier header protection (`order_number`, `invoice_number`, `reference_number`, `tracking_number`, `customer_id`, `zip_code`, `phone`, `sku`, and related identifiers).
- Preserved high-precision numeric values (`>15` significant digits) as exact `Decimal` values in CSV output and exact text strings in `.xlsx` output so Excel does not round them.
- Loaded Excel `.xlsx` sheets with `dtype=str` and `keep_default_na=False` while normalizing midnight-only dates and preserving non-midnight datetimes, leading-zero identifiers, high-precision numeric text, and literal `"N/A"`/`"NA"`/`"null"`/`"None"` strings separately from blank cells in both headered and `--no-header` runs.
- Added multi-worksheet detection for Excel files (emitting a warning and `skipped` notice when sheets beyond Sheet 1 are present) and enabled Excel header validation (`has_real_header=True`).

### CLI, Packaging & Documentation
- Added lossless `backslashreplace` console output fallback in `cli.py` to prevent `UnicodeEncodeError` crashes on non-UTF-8 terminals (such as Windows `cp1252`).
- Declared the `excel-legacy` optional extra (`xlrd>=2.0.1`) for reading `.xls` files, changed `--fix` default output for `.xls` inputs to `<stem>.clean.xlsx` (rejecting explicit `.xls` output paths cleanly), and updated `pyproject.toml` metadata and `README.md`.
- Added regression suites in `tests/test_currency_locale.py` and `tests/test_xlsx.py`.

## [0.1.0] - 2026-12-13

- Initial release of `csv-doctor` (`csv-doctor-toolkit`) CLI, profiler, safe `--fix` cleaner, and HTML report generator.
