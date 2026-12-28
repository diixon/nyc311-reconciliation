"""KPI definitions.

Every KPI carries the predicate that produced its numerator, and that predicate is written
into core.kpi and into the workbook. A reader takes a number off the KPI sheet, copies the
drill statement, and gets the rows behind it. That is the whole point of the pack.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Kpi:
    id: str
    label: str
    numerator: str
    denominator: str = "1=1"
    source: str = "core"
    unit: str = "share"

    @property
    def drill(self) -> str:
        table = "core.requests" if self.source == "core" else "stg.requests"
        return f"select count(*) from {table} where run_id = :run_id and ({self.numerator})"


KPIS: tuple[Kpi, ...] = (
    Kpi("total", "Requests in the window", "1=1", unit="count"),
    Kpi("closed_share", "Closed at least once", "closed_at is not null"),
    Kpi("open_share", "Still open at refresh time", "closed_at is null"),
    Kpi("geo_share", "Has usable coordinates", "latitude is not null and longitude is not null"),
    Kpi("zip_share", "Has a five-digit ZIP", "incident_zip is not null"),
    Kpi("borough_share", "Borough is one of the five",
        "borough in ('MANHATTAN','BROOKLYN','QUEENS','BRONX','STATEN ISLAND')"),
    Kpi("heat_share", "Heat and hot water complaints", "complaint_type = 'HEAT/HOT WATER'"),
    Kpi("noise_share", "Residential noise complaints", "complaint_type = 'Noise - Residential'"),
    Kpi("repaired_share", "Rows the pipeline repaired", "repairs is not null"),
    Kpi("flagged_share", "Rows the pipeline flagged", "flags is not null"),
    Kpi("rejected_share", "Rows the pipeline rejected", "1=1", source="stg", unit="share_of_staged"),
    Kpi("duplicate_share", "Duplicate unique_keys collapsed", "1=1", source="audit", unit="share_of_staged"),
)


def compute(conn, run_id: int) -> list[dict]:
    run = conn.execute("select * from audit.run where run_id = ?", (run_id,)).fetchone()
    results = []
    for kpi in KPIS:
        if kpi.source == "core":
            numerator = conn.execute(
                f"select count(*) from core.requests where run_id = ? and ({kpi.numerator})",
                (run_id,)).fetchone()[0]
            denominator = conn.execute(
                "select count(*) from core.requests where run_id = ?", (run_id,)).fetchone()[0]
        elif kpi.source == "stg":
            numerator = conn.execute(
                "select count(*) from reject.requests where run_id = ?", (run_id,)).fetchone()[0]
            denominator = run["rows_staged"] or conn.execute(
                "select count(*) from stg.requests where run_id = ?", (run_id,)).fetchone()[0] or 1
        else:
            numerator = run["rows_deduped"] or 0
            denominator = run["rows_staged"] or 1 or conn.execute(
                "select count(*) from stg.requests where run_id = ?", (run_id,)).fetchone()[0] or 1
        if kpi.unit == "count":
            value = float(numerator)
        else:
            value = round(numerator / denominator, 4) if denominator else 0.0
        results.append({
            "kpi_id": kpi.id, "label": kpi.label, "value": value,
            "numerator": numerator, "denominator": denominator,
            "drill": kpi.drill, "unit": kpi.unit,
        })
    conn.execute("delete from core.kpi where run_id = ?", (run_id,))
    conn.executemany(
        "insert into core.kpi (run_id, kpi_id, label, value, numerator, denominator, drill) "
        "values (?, ?, ?, ?, ?, ?, ?)",
        [(run_id, row["kpi_id"], row["label"], row["value"], row["numerator"],
          row["denominator"], row["drill"]) for row in results],
    )
    return results
