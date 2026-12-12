# Demo: `examples/messy_customers.csv`

A 10-row, 7-column customer export, designed to exercise every repair csv-doctor
can make safely, plus a few it deliberately refuses.

## What is wrong with it

| Problem | Where |
| --- | --- |
| Header cells padded with spaces | ` customer id `, `Email `, ` Region` |
| Cell values padded with spaces | names, emails, numbers, regions |
| Dates in three formats | `01/15/2024`, `2024-02-01`, `Jan 3 2024`, `03/04/2024` |
| Currency and thousands separators | `$1,200`, `$1,200` |
| Booleans written five ways | `Yes`, `TRUE`, `1`, `no`, `N `, `YES` |
| Bare number mixed with currency | `0`, `450.00`, `87.5` |
| One completely empty row | row 6 |
| Non-ASCII text in a non-UTF-8 file | `José Alvarez`, `Müller Hans`, `Zoë François` (file is cp1252) |
| One deliberately malformed row | row 3, an unquoted comma inside ` 2,300.50 ` |

## Run it

From the repository root, after `pip install -e .`:

```console
$ csv-doctor examples/messy_customers.csv
```

Expect: 10 data rows x 7 columns, 23 issues, exit code 1. Nothing is written.

Then apply the safe fixes and write a report:

```console
$ csv-doctor examples/messy_customers.csv --fix --report report.html
```

Expect: the analysis, then `Fixes applied (35)`, then confirmation that
`report.html` and `examples/messy_customers.clean.csv` were written. Exit code 1.

With rename-to-snake_case as well:

```console
$ csv-doctor examples/messy_customers.csv --fix --snake-headers
```

Expect the cleaned header row to read:

```csv
customer_id,customer_name,email,signup_date,active,revenue,region
```

## What to look for in the output

1. **Detection.** `cp1252` is picked over UTF-8, and the accented names survive intact in the cleaned file.
2. **Date evidence.** Each date issue shows the mapping it applied, `'03/04/2024 -> 2024-04-03'`, so you can audit the day-first convention.
3. **The refusal.** Row 3 stays visibly broken in the cleaned output instead of being guessed at, and the profiler keeps it flagged as a mixed type.
4. **No phantom duplicates.** The three repeated customers differ by `customer id`, so they are not exact duplicates and all rows survive.
5. **The HTML report.** Open `report.html` in any browser. It is one self-contained file with no external requests.

## Clean up

```console
$ rm examples/messy_customers.clean.csv report.html
```
