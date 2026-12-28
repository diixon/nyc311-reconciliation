"""The workbook a reader actually opens: what ran, what the numbers are, what was thrown
away and why, and how each layer reconciles to the one above it."""
from __future__ import annotations

from pathlib import Path

import xlsxwriter

from . import rules

HEADER = {"bold": True, "bg_color": "#1f3864", "font_color": "#ffffff", "border": 1, "border_color": "#bfbfbf"}
TITLE = {"bold": True, "font_size": 14, "font_color": "#1f3864"}
MONO = {"font_name": "Courier New", "font_size": 8}


def build(conn, run_id: int, path: Path, exception_rows: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    run = conn.execute("select * from audit.run where run_id = ?", (run_id,)).fetchone()
    workbook = xlsxwriter.Workbook(str(path))
    # A sheet that prints across four pages is a sheet nobody prints. Landscape, fit to one
    # page wide, header row repeated.
    formats = {
        "header": workbook.add_format(HEADER),
        "title": workbook.add_format(TITLE),
        "mono": workbook.add_format(MONO),
        "pct": workbook.add_format({"num_format": "0.00%"}),
        "int": workbook.add_format({"num_format": "#,##0"}),
        "wrap": workbook.add_format({"text_wrap": True, "valign": "top"}),
    }

    _run_sheet(workbook, formats, run, conn, run_id)
    _kpi_sheet(workbook, formats, conn, run_id)
    _exceptions_sheet(workbook, formats, conn, run_id, exception_rows)
    _lineage_sheet(workbook, formats, conn, run_id, run)
    for sheet in workbook.worksheets():
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        sheet.set_paper(9)
        sheet.set_margins(0.3, 0.3, 0.4, 0.4)
    workbook.close()
    return path


def _run_sheet(workbook, formats, run, conn, run_id):
    sheet = workbook.add_worksheet("Run")
    sheet.set_column(0, 0, 26)
    sheet.set_column(1, 1, 70)
    sheet.write(0, 0, "NYC 311 reconciliation pack", formats["title"])
    rows = [
        ("Run id", run["run_id"]),
        ("Window", f"{run['window_start']} to {run['window_end']} (created_date, half-open)"),
        ("Started", run["started_at"]),
        ("Finished", run["finished_at"]),
        ("Status", run["status"]),
        ("Pages landed", run["pages"]),
        ("Rows landed (raw)", run["rows_landed"]),
        ("Rows staged", run["rows_staged"]),
        ("Rows typed (core)", run["rows_typed"]),
        ("Rows rejected", run["rows_rejected"]),
        ("Rows repaired", run["rows_repaired"]),
        ("Rows flagged", run["rows_flagged"]),
        ("Duplicate keys collapsed", run["rows_deduped"]),
        ("Notes", run["notes"]),
    ]
    for index, (label, value) in enumerate(rows, start=2):
        sheet.write(index, 0, label, formats["header"])
        sheet.write(index, 1, value if value is not None else "")
    sheet.freeze_panes(1, 0)


def _kpi_sheet(workbook, formats, conn, run_id):
    sheet = workbook.add_worksheet("KPI")
    headers = ["KPI", "Label", "Value", "Numerator", "Denominator", "Unit", "Drill (paste into SQLite)"]
    for column, header in enumerate(headers):
        sheet.write(0, column, header, formats["header"])
    sheet.set_column(0, 0, 18)
    sheet.set_column(1, 1, 42)
    sheet.set_column(2, 2, 10)
    sheet.set_column(3, 5, 12)
    sheet.set_column(6, 6, 96)
    rows = conn.execute("select * from core.kpi where run_id = ? order by rowid", (run_id,)).fetchall()
    for index, row in enumerate(rows, start=1):
        sheet.write(index, 0, row["kpi_id"])
        sheet.write(index, 1, row["label"])
        if row["value"] is not None and row["kpi_id"].startswith("total"):
            sheet.write_number(index, 2, row["value"], formats["int"])
        else:
            sheet.write_number(index, 2, row["value"], formats["pct"])
        sheet.write_number(index, 3, row["numerator"], formats["int"])
        sheet.write_number(index, 4, row["denominator"], formats["int"])
        sheet.write(index, 5, "share" if not row["kpi_id"].startswith("total") else "count")
        sheet.write(index, 6, row["drill"].replace(":run_id", str(run_id)), formats["mono"])
    sheet.freeze_panes(1, 0)
    sheet.autofilter(0, 0, len(rows), len(headers) - 1)


def _exceptions_sheet(workbook, formats, conn, run_id, sample_rows):
    sheet = workbook.add_worksheet("Exceptions")
    headers = ["Rule", "Field", "Rows", "Share of staged", "What the rule means"]
    for column, header in enumerate(headers):
        sheet.write(0, column, header, formats["header"])
    sheet.set_column(0, 0, 8)
    sheet.set_column(1, 1, 16)
    sheet.set_column(2, 2, 10)
    sheet.set_column(3, 3, 14)
    sheet.set_column(4, 4, 90)
    summary = conn.execute(
        """select r.rule_id, r.field, count(*) as n, r.reason
             from reject.requests r where r.run_id = ?
            group by r.rule_id, r.field, r.reason order by n desc""",
        (run_id,)).fetchall()
    staged = conn.execute("select rows_staged from audit.run where run_id = ?", (run_id,)).fetchone()[0] or 1
    for index, row in enumerate(summary, start=1):
        sheet.write(index, 0, row["rule_id"])
        sheet.write(index, 1, row["field"])
        sheet.write_number(index, 2, row["n"], formats["int"])
        sheet.write_number(index, 3, row["n"] / staged, formats["pct"])
        sheet.write(index, 4, row["reason"], formats["wrap"])
    # The other half of the exceptions story: rows kept but changed, or kept and marked.
    start = len(summary) + 3
    sheet.write(start, 0, "Repairs and flags applied (rows kept, not rejected)", formats["title"])
    for column, header in enumerate(["Rule", "Effect", "Rows", "Share of typed", "What the rule means"]):
        sheet.write(start + 1, column, header, formats["header"])
    kept = conn.execute("select rows_typed from audit.run where run_id = ?", (run_id,)).fetchone()[0] or 1
    kept_rows = conn.execute(
        """select rule_id, count(*) as n from (
               select value as rule_id from core.requests, json_each('["' || replace(coalesce(repairs,''), ' ', '","') || '"]')
                where run_id = ? and repairs is not null
               union all
               select value as rule_id from core.requests, json_each('["' || replace(coalesce(flags,''), ' ', '","') || '"]')
                where run_id = ? and flags is not null) group by rule_id order by n desc""",
        (run_id, run_id)).fetchall()
    registry = rules.load(Path(__file__).resolve().parent.parent.parent / "config" / "rules.yml")
    effects = {rule.id: rule.action for rule in registry}
    reasons = {rule.id: rule.description for rule in registry}
    for offset, row in enumerate(kept_rows, start=start + 2):
        sheet.write(offset, 0, row["rule_id"])
        sheet.write(offset, 1, effects.get(row["rule_id"], "?"))
        sheet.write_number(offset, 2, row["n"], formats["int"])
        sheet.write_number(offset, 3, row["n"] / kept, formats["pct"])
        sheet.write(offset, 4, reasons.get(row["rule_id"], ""), formats["wrap"])

    start = start + len(kept_rows) + 4
    sheet.write(start, 0, "Sample of rejected rows", formats["title"])
    detail_headers = ["Rule", "unique_key", "Field", "Observed value", "Reason"]
    for column, header in enumerate(detail_headers):
        sheet.write(start + 1, column, header, formats["header"])
    details = conn.execute(
        """select rule_id, unique_key, field, observed, reason
             from reject.requests where run_id = ? order by reject_id limit ?""",
        (run_id, sample_rows)).fetchall()
    for offset, row in enumerate(details, start=start + 2):
        sheet.write(offset, 0, row["rule_id"])
        sheet.write(offset, 1, row["unique_key"])
        sheet.write(offset, 2, row["field"])
        sheet.write(offset, 3, (row["observed"] or "")[:60])
        sheet.write(offset, 4, row["reason"], formats["wrap"])


def _lineage_sheet(workbook, formats, conn, run_id, run):
    sheet = workbook.add_worksheet("Lineage")
    headers = ["Step", "From", "To", "Rows in", "Rows out", "Difference", "Why the difference is allowed"]
    for column, header in enumerate(headers):
        sheet.write(0, column, header, formats["header"])
    sheet.set_column(0, 0, 34)
    sheet.set_column(1, 5, 14)
    sheet.set_column(6, 6, 78)
    raw_count = conn.execute("select count(*) from raw.requests where run_id = ?", (run_id,)).fetchone()[0]
    stg_count = conn.execute("select count(*) from stg.requests where run_id = ?", (run_id,)).fetchone()[0]
    core_count = conn.execute("select count(*) from core.requests where run_id = ?", (run_id,)).fetchone()[0]
    rej_count = conn.execute("select count(*) from reject.requests where run_id = ?", (run_id,)).fetchone()[0]
    pages = conn.execute("select coalesce(sum(row_count), 0) from audit.page where run_id = ?", (run_id,)).fetchone()[0]
    steps = [
        ("API pages -> raw.requests", "API", "raw", pages, raw_count, "none: raw is the page as landed"),
        ("raw.requests -> stg.requests", "raw", "stg", raw_count, stg_count, "none: staging parses, it does not filter"),
        ("stg.requests -> core + reject", "stg", "core", stg_count, core_count, f"{rej_count} rows rejected, {run['rows_deduped']} duplicate keys collapsed"),
        ("reject.requests", "stg", "reject", stg_count, rej_count, "each rejected row names the rule that stopped it"),
    ]
    for index, (label, source, target, rows_in, rows_out, why) in enumerate(steps, start=1):
        sheet.write(index, 0, label)
        sheet.write(index, 1, source)
        sheet.write(index, 2, target)
        sheet.write_number(index, 3, rows_in, formats["int"])
        sheet.write_number(index, 4, rows_out, formats["int"])
        sheet.write_number(index, 5, rows_out - rows_in, formats["int"])
        sheet.write(index, 6, why, formats["wrap"])
    sheet.freeze_panes(1, 0)
