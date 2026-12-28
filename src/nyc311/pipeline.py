"""Staging, rule evaluation and the typed/reject split.

Each step is one SQL statement over a set rather than a Python loop over rows: 348,241 rows
take seconds in SQL and minutes in Python, and the reconciliation is only worth reading if
the counts come from the same statements that moved the rows.
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import rules as rule_registry
from .config import Config

STG_COLUMNS = (
    "unique_key", "created_date_raw", "closed_date_raw", "created_at", "closed_at",
    "agency", "agency_name", "complaint_type", "descriptor", "incident_zip", "borough",
    "status", "resolution_description", "latitude", "longitude", "community_board",
    "police_precinct", "council_district", "bbl", "due_date",
    "x_coordinate_state_plane", "y_coordinate_state_plane",
)

CORE_COLUMNS = (
    "unique_key", "created_at", "closed_at", "agency", "agency_name", "complaint_type",
    "descriptor", "incident_zip", "borough", "status", "resolution_description", "latitude",
    "longitude", "community_board", "police_precinct", "council_district", "bbl", "due_date",
)

NUMERIC = {"latitude", "longitude", "x_coordinate_state_plane", "y_coordinate_state_plane"}


def stage(conn, run_id: int) -> int:
    selects = []
    for column in STG_COLUMNS:
        if column == "created_date_raw":
            selects.append("json_extract(payload, '$.created_date') as created_date_raw")
        elif column == "closed_date_raw":
            selects.append("json_extract(payload, '$.closed_date') as closed_date_raw")
        elif column in ("created_at", "closed_at"):
            source = "created_date" if column == "created_at" else "closed_date"
            # Socrata returns '2025-01-01T00:00:00.000'. Keep second precision and otherwise
            # leave the text alone, so a malformed date stays visible instead of becoming null.
            selects.append(f"substr(json_extract(payload, '$.{source}'), 1, 19) as {column}")
        elif column in NUMERIC:
            selects.append(f"cast(json_extract(payload, '$.{column}') as real) as {column}")
        else:
            selects.append(f"json_extract(payload, '$.{column}') as {column}")
    conn.execute(
        f"insert into stg.requests (run_id, raw_id, {', '.join(STG_COLUMNS)}) "
        f"select ?, raw_id, {', '.join(selects)} from raw.requests where run_id = ?",
        (run_id, run_id),
    )
    return conn.execute("select count(*) from stg.requests where run_id = ?", (run_id,)).fetchone()[0]


def _reject_predicate(rule_list) -> str:
    return " or ".join(f"m.{rule.flag_column} = 1" for rule in rule_list) or "0"


def apply_rules(conn, cfg: Config, run_id: int, rule_list) -> dict:
    reject_rules = rule_registry.by_action(rule_list, "reject")
    repair_rules = rule_registry.by_action(rule_list, "repair")
    flag_rules = rule_registry.by_action(rule_list, "flag")

    conn.execute("drop table if exists temp.matches")
    conn.execute(f"create temp table matches as {rule_registry.match_cte(rule_list)}",
                 {"run_id": run_id, "window_start": cfg.window_start, "window_end": cfg.window_end})

    # Rejects, first match wins: a row carries the rule that stopped it, not every rule that
    # would also have matched.
    rejected = 0
    earlier: list = []
    for rule in reject_rules:
        conn.execute(
            f"""insert into reject.requests
                    (run_id, stg_id, unique_key, rule_id, field, observed, reason, rejected_at)
                select ?, s.stg_id, s.unique_key, ?, ?, cast(s.{rule.field} as text), ?, ?
                  from temp.matches m
                  join stg.requests s on s.stg_id = m.stg_id
                 where m.{rule.flag_column} = 1 and not ({_reject_predicate(earlier)})""",
            (run_id, rule.id, rule.field, rule.description,
             datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
        rejected += conn.execute("select changes()").fetchone()[0]
        earlier.append(rule)

    typed_expressions = []
    for column in CORE_COLUMNS:
        expression = f"s.{column}"
        for rule in repair_rules:
            for repair_column, repair_expression in rule.repair:
                if repair_column == column:
                    expression = (f"case when m.{rule.flag_column} = 1 then {repair_expression} "
                                  f"else {expression} end")
        typed_expressions.append(f"{expression} as {column}")

    repairs = ("nullif(trim(" + " || ' ' || ".join(
        f"case when m.{rule.flag_column} = 1 then '{rule.id}' else '' end" for rule in repair_rules
    ) + "), '')")
    flags = ("nullif(trim(" + " || ' ' || ".join(
        f"case when m.{rule.flag_column} = 1 then '{rule.id}' else '' end" for rule in flag_rules
    ) + "), '')") if flag_rules else "null"

    conn.execute(
        f"""insert into core.requests (run_id, stg_id, {', '.join(CORE_COLUMNS)}, repairs, flags)
            select ?, s.stg_id, {', '.join(typed_expressions)}, {repairs}, {flags}
              from temp.matches m
              join stg.requests s on s.stg_id = m.stg_id
             where not ({_reject_predicate(reject_rules)})""",
        (run_id,),
    )
    typed_before_dedupe = conn.execute(
        "select count(*) from core.requests where run_id = ?", (run_id,)).fetchone()[0]

    # A record amended inside the window can arrive twice. Keep the last row landed, count the rest.
    conn.execute(
        """delete from core.requests
            where run_id = ?
              and request_id not in (
                  select max(request_id) from core.requests where run_id = ? group by unique_key)""",
        (run_id, run_id),
    )
    deduped = typed_before_dedupe - conn.execute(
        "select count(*) from core.requests where run_id = ?", (run_id,)).fetchone()[0]

    return {
        "rows_typed": typed_before_dedupe,
        "rows_deduped": deduped,
        "rows_rejected": rejected,
        "rows_repaired": conn.execute(
            "select count(*) from core.requests where run_id = ? and repairs is not null",
            (run_id,)).fetchone()[0],
        "rows_flagged": conn.execute(
            "select count(*) from core.requests where run_id = ? and flags is not null",
            (run_id,)).fetchone()[0],
    }
