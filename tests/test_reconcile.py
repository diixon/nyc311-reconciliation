"""End-to-end behaviour of the layers on a hand-built batch.

Seven staged rows, each written to trip exactly one rule, so the counts are predictable and
a regression shows up as a changed number rather than a vague failure.
"""
from pathlib import Path

import pytest

from nyc311 import config, db, pipeline, rules, verify

SCHEMA = Path(__file__).resolve().parent.parent / "sql" / "schema.sql"
RULES = Path(__file__).resolve().parent.parent / "config" / "rules.yml"

ROWS = [
    # unique_key, created_at, closed_at, borough, zip, lat, lon, agency, complaint, status
    ("K1", "2025-01-05T10:00:00", "2025-01-06T10:00:00", "MANHATTAN", "10001", 40.71, -74.01, "HPD", "HEAT/HOT WATER", "Closed"),
    (None, "2025-01-05T11:00:00", None, "BROOKLYN", "11201", 40.69, -73.99, "NYPD", "Noise - Residential", "Open"),
    ("K3", "not-a-date", None, "QUEENS", "11375", 40.72, -73.84, "DOT", "Street Condition", "Open"),
    ("K4", "2025-01-07T09:00:00", "2025-01-06T09:00:00", "BRONX", "10451", 40.82, -73.92, "HPD", "HEAT/HOT WATER", "Closed"),
    ("K5", "2025-01-08T09:00:00", "2025-01-09T09:00:00", "MANHATAN", "10002", 40.71, -73.98, "DSNY", "Dirty Condition", "Closed"),
    ("K6", "2025-01-09T09:00:00", "2025-01-10T09:00:00", "STATEN ISLAND", "N/A", 40.60, -74.08, "DEP", "Sewer", "Closed"),
    ("K7", "2025-01-10T09:00:00", None, "QUEENS", "11375", 40.72, -73.84, "HPD", "HEAT/HOT WATER", "Closed"),
]


@pytest.fixture()
def loaded(tmp_path):
    cfg = config.load()
    cfg = cfg.__class__(**{**cfg.__dict__,
                           "database": tmp_path / "test.sqlite",
                           "lock_file": tmp_path / "test.lock"})
    conn = db.connect(cfg.database, 5000)
    db.apply_schema(conn, SCHEMA.read_text(encoding="utf-8"))
    run_id = conn.execute(
        "insert into audit.run (window_start, window_end, started_at, status) "
        "values ('2025-01-01', '2025-01-16', '2025-01-16T00:00:00+00:00', 'running')").lastrowid
    conn.executemany(
        "insert into raw.requests (run_id, page_index, row_index, unique_key, payload) values (?, 0, ?, ?, ?)",
        [(run_id, index, row[0], '{"unique_key": %s}' % ('null' if row[0] is None else f'"{row[0]}"'))
         for index, row in enumerate(ROWS)])
    conn.executemany(
        """insert into stg.requests (run_id, raw_id, unique_key, created_at, closed_at, borough,
                                    incident_zip, latitude, longitude, agency, complaint_type, status)
           values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [(run_id, index + 1, *row) for index, row in enumerate(ROWS)])
    conn.execute("insert into audit.page (run_id, page_index, offset_rows, row_count, sha256, fetched_at) "
                 "values (?, 0, 0, ?, ?, '2025-01-16T00:00:00+00:00')",
                 (run_id, len(ROWS), "0" * 64))
    yield conn, cfg, run_id
    conn.close()


def test_the_layers_reconcile(loaded):
    conn, cfg, run_id = loaded
    registry = rules.load(RULES)
    counts = pipeline.apply_rules(conn, cfg, run_id, registry)
    conn.execute("update audit.run set rows_staged = 7, rows_deduped = ? where run_id = ?",
                 (counts["rows_deduped"], run_id))
    assert counts["rows_rejected"] == 2          # missing key, unparseable date
    assert counts["rows_repaired"] == 3          # close before create, bad borough, bad zip
    assert counts["rows_flagged"] == 1           # closed with no close time
    assert counts["rows_typed"] == 5
    failures = [item for item in verify.run(conn, run_id) if not item["ok"]]
    assert failures == []


def test_each_rejection_names_the_rule_that_stopped_it(loaded):
    conn, cfg, run_id = loaded
    pipeline.apply_rules(conn, cfg, run_id, rules.load(RULES))
    rows = dict(conn.execute("select unique_key, rule_id from reject.requests").fetchall())
    assert rows["K3"] == "R02"
    rejected_without_key = conn.execute(
        "select rule_id from reject.requests where unique_key is null").fetchone()[0]
    assert rejected_without_key == "R01"


def test_repairs_change_the_row_and_leave_a_trace(loaded):
    conn, cfg, run_id = loaded
    pipeline.apply_rules(conn, cfg, run_id, rules.load(RULES))
    repaired = dict(conn.execute(
        "select unique_key, repairs from core.requests where repairs is not null").fetchall())
    assert set(repaired) == {"K4", "K5", "K6"}
    closed_before_created = conn.execute(
        "select closed_at from core.requests where unique_key = 'K4'").fetchone()[0]
    assert closed_before_created is None
    borough = conn.execute("select borough from core.requests where unique_key = 'K5'").fetchone()[0]
    assert borough == "Unspecified"
    zip_code = conn.execute("select incident_zip from core.requests where unique_key = 'K6'").fetchone()[0]
    assert zip_code is None


def test_a_second_writer_is_refused_while_the_first_holds_the_lock(tmp_path):
    from nyc311.db import RefreshLocked, writer_lock
    lock = tmp_path / "refresh.lock"
    with writer_lock(lock):
        with pytest.raises(RefreshLocked):
            with writer_lock(lock):
                pass
