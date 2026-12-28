"""The invariants. Each one is a claim the README makes, expressed as a query.

A failing invariant is a bug in the pipeline, not a warning: `verify` exits non-zero.
"""
from __future__ import annotations

INVARIANTS = (
    ("I1", "every landed row is staged once",
     "select count(*) from raw.requests where run_id = :run_id",
     "select count(*) from stg.requests where run_id = :run_id"),
    ("I2", "staged rows are exactly typed + rejected + deduped",
     "select count(*) from stg.requests where run_id = :run_id",
     "select (select count(*) from core.requests where run_id = :run_id) "
     "+ (select count(*) from reject.requests where run_id = :run_id) "
     "+ (select coalesce(rows_deduped, 0) from audit.run where run_id = :run_id)"),
    ("I3", "core is unique on unique_key",
     "select count(*) from (select unique_key from core.requests where run_id = :run_id "
     "group by unique_key having count(*) > 1)",
     "select 0"),
    ("I4", "every rejected row points at a staged row of the same run",
     "select count(*) from reject.requests r where r.run_id = :run_id and not exists "
     "(select 1 from stg.requests s where s.stg_id = r.stg_id and s.run_id = r.run_id)",
     "select 0"),
    ("I5", "no typed row breaks a domain constraint",
     "select count(*) from core.requests where run_id = :run_id and ("
     "borough not in ('MANHATTAN','BROOKLYN','QUEENS','BRONX','STATEN ISLAND','Unspecified') "
     "or (closed_at is not null and closed_at < created_at) "
     "or (latitude is not null and (latitude < 40.4 or latitude > 41.0)) "
     "or (longitude is not null and (longitude < -74.3 or longitude > -73.6)) "
     "or (incident_zip is not null and incident_zip not glob '[0-9][0-9][0-9][0-9][0-9]'))",
     "select 0"),
    ("I6", "the borough breakdown adds up to the typed total",
     "select count(*) from core.requests where run_id = :run_id",
     "select coalesce(sum(n), 0) from (select count(*) as n from core.requests "
     "where run_id = :run_id group by borough)"),
    ("I7", "every KPI has a numerator",
     "select count(*) from core.kpi where run_id = :run_id",
     "select count(*) from core.kpi where run_id = :run_id and numerator is not null"),
    ("I8", "every page landed the row count it reported",
     "select coalesce(sum(row_count), 0) from audit.page where run_id = :run_id",
     "select count(*) from raw.requests where run_id = :run_id"),
)


def run(conn, run_id: int) -> list[dict]:
    results = []
    for code, description, left, right in INVARIANTS:
        params = {"run_id": run_id}
        left_value = conn.execute(left, params).fetchone()[0]
        right_value = conn.execute(right, params).fetchone()[0]
        results.append({"code": code, "invariant": description, "left": left_value,
                        "right": right_value, "ok": left_value == right_value})
    return results
