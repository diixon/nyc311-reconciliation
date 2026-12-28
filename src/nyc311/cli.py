"""Command line entry point.

    python3 -m nyc311 refresh             land the window, rebuild every layer, write the workbook
    python3 -m nyc311 refresh --reuse     rebuild from the last landing instead of downloading again
    python3 -m nyc311 verify              check the invariants, exit non-zero if one fails
    python3 -m nyc311 kpi                 print the KPI sheet as JSON
    python3 -m nyc311 bench               percentile latency of the KPI and reconciliation statements
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config as config_module
from . import db, excel, kpi, landing, pipeline, rules, verify

SCHEMA = Path(__file__).resolve().parent.parent.parent / "sql" / "schema.sql"


def _percentile(samples: list[float], pct: float) -> float:
    if len(samples) == 1:
        return samples[0]
    rank = (len(samples) - 1) * (pct / 100.0)
    lower = int(rank)
    upper = min(lower + 1, len(samples) - 1)
    return samples[lower] * (1 - (rank - lower)) + samples[upper] * (rank - lower)


def _start_run(conn, cfg, reuse: bool, timings: dict):
    """Return (run_id, landing_summary), landing the window unless we are rebuilding a
    previous landing of the same window."""
    if reuse:
        existing = conn.execute(
            "select r.run_id from audit.run r where r.window_start = ? and r.window_end = ? "
            "and exists (select 1 from raw.requests q where q.run_id = r.run_id) "
            "order by r.run_id desc limit 1",
            (cfg.window_start, cfg.window_end)).fetchone()
    else:
        existing = None

    if existing is not None:
        run_id = existing["run_id"]
        for table in ("stg.requests", "core.requests", "reject.requests", "core.kpi"):
            conn.execute(f"delete from {table} where run_id = ?", (run_id,))
        landed = {
            "rows": conn.execute("select count(*) from raw.requests where run_id = ?", (run_id,)).fetchone()[0],
            "pages": conn.execute("select count(*) from audit.page where run_id = ?", (run_id,)).fetchone()[0],
            "retry_delays_ms": [],
        }
        landed["declared_total"] = landed["rows"]
        timings["land"] = 0.0
        conn.execute("update audit.run set status = 'running', finished_at = null where run_id = ?", (run_id,))
        return run_id, landed

    run_id = conn.execute(
        "insert into audit.run (window_start, window_end, started_at, status) values (?, ?, ?, 'running')",
        (cfg.window_start, cfg.window_end,
         datetime.now(timezone.utc).isoformat(timespec="seconds"))).lastrowid
    mark = time.perf_counter()
    landed = landing.land_window(conn, cfg, run_id)
    timings["land"] = round((time.perf_counter() - mark) * 1000, 1)
    return run_id, landed


def refresh(cfg, reuse: bool = False) -> dict:
    timings: dict[str, float] = {}
    with db.writer_lock(cfg.lock_file):
        conn = db.connect(cfg.database, cfg.busy_timeout_ms)
        try:
            db.apply_schema(conn, SCHEMA.read_text(encoding="utf-8"))
            rule_list = rules.load(cfg.rules_path)
            with db.immediate(conn):
                run_id, landed = _start_run(conn, cfg, reuse, timings)
                mark = time.perf_counter()
                staged = pipeline.stage(conn, run_id)
                timings["stage"] = round((time.perf_counter() - mark) * 1000, 1)
                mark = time.perf_counter()
                counts = pipeline.apply_rules(conn, cfg, run_id, rule_list)
                timings["rules"] = round((time.perf_counter() - mark) * 1000, 1)
                # Counts first: two KPIs are shares of the staged total, and the run row is
                # where that total lives.
                conn.execute(
                    """update audit.run
                          set pages = ?, rows_landed = ?, rows_staged = ?, rows_typed = ?,
                              rows_rejected = ?, rows_repaired = ?, rows_flagged = ?,
                              rows_deduped = ?, notes = ?
                        where run_id = ?""",
                    (landed["pages"], landed["rows"], staged, counts["rows_typed"],
                     counts["rows_rejected"], counts["rows_repaired"], counts["rows_flagged"],
                     counts["rows_deduped"],
                     f"retry delays ms: {landed['retry_delays_ms'] or 'none'}; "
                     f"declared total {landed['declared_total']}", run_id))
                mark = time.perf_counter()
                kpi.compute(conn, run_id)
                timings["kpi"] = round((time.perf_counter() - mark) * 1000, 1)
                conn.execute(
                    "update audit.run set finished_at = ?, status = 'succeeded' where run_id = ?",
                    (datetime.now(timezone.utc).isoformat(timespec="seconds"), run_id))
            mark = time.perf_counter()
            excel.build(conn, run_id, cfg.excel_path, cfg.exceptions_sample_rows)
            timings["excel"] = round((time.perf_counter() - mark) * 1000, 1)
            run = dict(conn.execute("select * from audit.run where run_id = ?", (run_id,)).fetchone())
            invariants = verify.run(conn, run_id)
            return {"run_id": run_id, "run": run, "timings_ms": timings,
                    "excel": str(cfg.excel_path), "invariants": invariants,
                    "invariants_ok": all(item["ok"] for item in invariants)}
        finally:
            conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["refresh", "verify", "kpi", "bench"])
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--reuse", action="store_true",
                        help="rebuild the layers from the last landing of this window")
    args = parser.parse_args(argv)
    cfg = config_module.load()

    if args.command == "refresh":
        result = refresh(cfg, reuse=args.reuse)
        print(json.dumps(result, indent=2, default=str))
        return 0 if result["invariants_ok"] else 1

    conn = db.connect(cfg.database, cfg.busy_timeout_ms)
    try:
        run_id = args.run_id or conn.execute(
            "select max(run_id) from audit.run where status = 'succeeded'").fetchone()[0]
        if run_id is None:
            raise SystemExit("no successful run found; run `python3 -m nyc311 refresh` first")
        if args.command == "verify":
            results = verify.run(conn, run_id)
            failures = [item for item in results if not item["ok"]]
            print(json.dumps({"run_id": run_id, "checks": results, "failures": failures}, indent=2))
            return 0 if not failures else 1
        if args.command == "kpi":
            print(json.dumps(kpi.compute(conn, run_id), indent=2))
            return 0
        if args.command == "bench":
            return _bench(conn, run_id, args.iterations)
    finally:
        conn.close()
    return 0


def _bench(conn, run_id: int, iterations: int) -> int:
    statements = {
        "kpi_recompute": [k.drill.replace(":run_id", "?") for k in kpi.KPIS[:6]],
        "borough_breakdown": [
            "select borough, count(*) from core.requests where run_id = ? group by borough"],
        "exceptions_by_rule": [
            "select rule_id, count(*) from reject.requests where run_id = ? group by rule_id"],
        "reconciliation_counts": [
            "select (select count(*) from raw.requests where run_id = ?), "
            "(select count(*) from stg.requests where run_id = ?), "
            "(select count(*) from core.requests where run_id = ?)"],
    }
    results = {}
    for label, batch in statements.items():
        samples = []
        for _ in range(iterations):
            started = time.perf_counter()
            for statement in batch:
                params = (run_id, run_id, run_id) if statement.count("?") == 3 else (run_id,)
                conn.execute(statement, params).fetchall()
            samples.append((time.perf_counter() - started) * 1000)
        samples.sort()
        results[label] = {"n": len(samples),
                          "p50_ms": round(_percentile(samples, 50), 2),
                          "p95_ms": round(_percentile(samples, 95), 2),
                          "p99_ms": round(_percentile(samples, 99), 2),
                          "mean_ms": round(statistics.fmean(samples), 2)}
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
