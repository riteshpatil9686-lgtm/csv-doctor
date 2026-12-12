"""Render a profile as terminal text or a self-contained HTML page."""

from __future__ import annotations

import html
from datetime import datetime

from .fixer import FixLog
from .profiler import Profile

TYPE_LABELS = {
    "int": "integer",
    "float": "number",
    "date": "date",
    "boolean": "boolean",
    "string": "text",
    "mixed": "mixed",
    "empty": "empty",
}


def _percent(profile: Profile) -> str:
    cells = profile.rows * profile.columns
    return "0.0" if cells == 0 else f"{100 * profile.missing_total / cells:.1f}"


def render_terminal(profile: Profile, loaded: object, log: FixLog | None = None) -> str:
    """The report printed to the console."""
    lines: list[str] = []
    add = lines.append
    add(f"File:      {profile.path}")
    add(f"Format:    {loaded.kind.upper()}  encoding={loaded.encoding}  delimiter={loaded.delimiter!r}")
    add(f"Shape:     {profile.rows} data rows x {profile.columns} columns")
    add(f"Missing:   {profile.missing_total} cell(s) ({_percent(profile)}%)")
    add("")

    add("Columns")
    add("-" * 72)
    add(f"{'column':<24}{'type':<12}{'missing':>8}{'unique types':>15}")
    for column in profile.column_profiles:
        label = TYPE_LABELS.get(column.inferred_type, column.inferred_type)
        add(f"{column.name[:23]:<24}{label:<12}{column.missing:>8}{len(column.types_seen):>15}")
    add("")

    if profile.issues:
        add(f"Issues ({len(profile.issues)})")
        add("-" * 72)
        for issue in profile.issues:
            where = f" [{issue.column}]" if issue.column else ""
            fixable = "  (fixable with --fix)" if issue.fixable else ""
            add(f"{issue.severity.upper():<8}{issue.message}{where}{fixable}")
            for example in issue.examples[:3]:
                add(f"        {example!r}")
    else:
        add("Issues (0)")
        add("-" * 72)
        add("No problems found. The file looks clean.")
    add("")

    if log is not None:
        add(f"Fixes applied ({log.fixes_applied})")
        add("-" * 72)
        if log.entries:
            for entry in log.entries:
                where = f" [{entry.column}]" if entry.column else ""
                add(f"{entry.name:<30}{entry.count:>5}{where}")
        else:
            add("Nothing to fix.")
        for note in log.skipped:
            add(f"skipped: {note}")
        add("")
        add(f"Result:    {len(log.dataframe)} rows x {len(log.dataframe.columns)} columns")
    return "\n".join(lines)


def _cell(text: object) -> str:
    return html.escape(str(text))


def render_html(profile: Profile, loaded: object, log: FixLog | None = None) -> str:
    """A single HTML file with inline CSS, safe to open without a network."""
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    rows = []
    for column in profile.column_profiles:
        label = TYPE_LABELS.get(column.inferred_type, column.inferred_type)
        rows.append(
            "<tr><td>{}</td><td>{}</td><td class=n>{}</td><td class=n>{:.1f}%</td></tr>".format(
                _cell(column.name), _cell(label), column.missing, column.missing_percent
            )
        )
    if rows:
        column_table = "<table><thead><tr><th>Column</th><th>Type</th><th>Missing</th><th>Missing %</th></tr></thead><tbody>{}</tbody></table>".format(
            "\n".join(rows)
        )
    else:
        column_table = "<p>No columns.</p>"

    if profile.issues:
        items = []
        for issue in profile.issues:
            where = f" <code>{_cell(issue.column)}</code>" if issue.column else ""
            tag = "fixable" if issue.fixable else "manual"
            examples = "".join(f"<li><code>{_cell(example)}</code></li>" for example in issue.examples[:3])
            items.append(
                f"<li><span class='sev {_cell(issue.severity)}'>{_cell(issue.severity)}</span>"
                f"<span class='tag'>{tag}</span> {_cell(issue.message)}{where}"
                f"{f'<ul>{examples}</ul>' if examples else ''}</li>"
            )
        issues_block = "<ul class=issues>{}</ul>".format("".join(items))
    else:
        issues_block = "<p class=ok>No problems found.</p>"

    fixes_block = ""
    if log is not None:
        parts = "".join(
            "<tr><td>{}</td><td class=n>{}</td><td>{}</td></tr>".format(
                _cell(entry.name), entry.count, _cell(entry.column or "")
            )
            for entry in log.entries
        )
        skipped = "".join(f"<li>{_cell(note)}</li>" for note in log.skipped)
        fixes_block = (
            "<h2>Fixes applied</h2>"
            "<table><thead><tr><th>Fix</th><th>Count</th><th>Column</th></tr></thead>"
            f"<tbody>{parts}</tbody></table>"
            + (f"<p>Skipped:</p><ul>{skipped}</ul>" if skipped else "")
            + f"<p>Result: {len(log.dataframe)} rows x {len(log.dataframe.columns)} columns</p>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>csv-doctor report: {_cell(profile.path)}</title>
<style>
:root {{ color-scheme: light dark; }}
body {{ font: 15px/1.5 system-ui, -apple-system, Segoe UI, sans-serif; margin: 2rem auto; max-width: 960px; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; margin-bottom: .25rem; }}
h2 {{ font-size: 1.1rem; margin-top: 2rem; }}
table {{ border-collapse: collapse; width: 100%; margin-top: .5rem; }}
th, td {{ text-align: left; padding: .4rem .6rem; border-bottom: 1px solid #8883; }}
th {{ font-weight: 600; }}
td.n, th.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
.meta {{ color: #666; }}
ul.issues {{ padding-left: 1.1rem; }}
ul.issues li {{ margin: .35rem 0; }}
.sev {{ font-size: .75rem; text-transform: uppercase; padding: .1rem .35rem; border-radius: 4px; background: #8882; margin-right: .35rem; }}
.sev.warning {{ background: #d9822b22; color: #b5651d; }}
.tag {{ font-size: .7rem; text-transform: uppercase; color: #666; margin-right: .35rem; }}
code {{ background: #8881; padding: .05rem .25rem; border-radius: 3px; }}
.ok {{ color: #2e7d32; }}
</style>
</head>
<body>
<h1>csv-doctor report</h1>
<p class="meta">{_cell(profile.path)} &middot; {profile.rows} rows x {profile.columns} columns
&middot; {_cell(loaded.kind.upper())}, encoding {_cell(loaded.encoding)}, delimiter {_cell(repr(loaded.delimiter))}
&middot; generated {generated}</p>
<p>{profile.missing_total} missing cell(s) ({_percent(profile)}%)</p>
<h2>Columns</h2>
{column_table}
<h2>Issues ({len(profile.issues)})</h2>
{issues_block}
{fixes_block}
</body>
</html>
"""
