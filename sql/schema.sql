-- Four layers, each with a count that must reconcile with the one above it.
--   raw.requests    the record as landed, payload untouched
--   stg.requests    parsed, still text, no typing decisions made
--   core.requests   typed, repaired, one row per unique_key
--   reject.requests rows that could not be trusted, with the rule that rejected them
-- audit.run / audit.page   counts per layer per run, so a reader can check the claim
--
-- No foreign keys across layers: SQLite cannot reference a table in another attached
-- database, and every layer here is its own file. The relationships are enforced by the
-- invariants in src/nyc311/verify.py (I1, I4) and by the pipeline writing the layers in
-- one transaction, so a rejected row can never outlive its staged row.

create table if not exists audit.run (
    run_id        integer primary key autoincrement,
    window_start  text not null,
    window_end    text not null,
    started_at    text not null,
    finished_at   text,
    status        text not null,
    pages         integer,
    rows_landed   integer,
    rows_staged   integer,
    rows_typed    integer,
    rows_rejected integer,
    rows_repaired integer,
    rows_flagged  integer,
    rows_deduped  integer,
    notes         text,
    constraint run_status_known check (status in ('running', 'succeeded', 'failed'))
);

create table if not exists audit.page (
    run_id      integer not null,
    page_index  integer not null,
    offset_rows integer not null,
    row_count   integer not null,
    sha256      text not null,
    fetched_at  text not null,
    primary key (run_id, page_index)
);

create table if not exists raw.requests (
    raw_id      integer primary key autoincrement,
    run_id      integer not null,
    page_index  integer not null,
    row_index   integer not null,
    unique_key  text,
    payload     text not null,
    unique (run_id, page_index, row_index)
);

create table if not exists stg.requests (
    stg_id                 integer primary key autoincrement,
    run_id                 integer not null,
    raw_id                 integer not null,
    unique_key             text,
    created_date_raw       text,
    closed_date_raw        text,
    created_at             text,
    closed_at              text,
    agency                 text,
    agency_name            text,
    complaint_type         text,
    descriptor             text,
    incident_zip           text,
    borough                text,
    status                 text,
    resolution_description text,
    latitude               real,
    longitude              real,
    community_board        text,
    police_precinct        text,
    council_district       text,
    bbl                    text,
    due_date               text,
    x_coordinate_state_plane real,
    y_coordinate_state_plane real,
    unique (run_id, raw_id)
);

create table if not exists core.requests (
    request_id             integer primary key autoincrement,
    run_id                 integer not null,
    stg_id                 integer not null,
    unique_key             text not null,
    created_at             text not null,
    closed_at              text,
    agency                 text,
    agency_name            text,
    complaint_type         text,
    descriptor             text,
    incident_zip           text,
    borough                text not null,
    status                 text,
    resolution_description text,
    latitude               real,
    longitude              real,
    community_board        text,
    police_precinct        text,
    council_district       text,
    bbl                    text,
    due_date               text,
    repairs                text,
    flags                  text,
    unique (run_id, unique_key)
);

create table if not exists reject.requests (
    reject_id  integer primary key autoincrement,
    run_id     integer not null,
    stg_id     integer not null,
    unique_key text,
    rule_id    text not null,
    field      text not null,
    observed   text,
    reason     text not null,
    rejected_at text not null,
    unique (run_id, stg_id, rule_id)
);

create table if not exists core.kpi (
    run_id      integer not null,
    kpi_id      text not null,
    label       text not null,
    value       real not null,
    numerator   integer,
    denominator integer,
    drill       text not null,
    primary key (run_id, kpi_id)
);

-- SQLite wants the schema on the index name, not on the table: `core.idx_... on requests`.
create index if not exists core.idx_core_borough on requests (run_id, borough);
create index if not exists core.idx_core_complaint on requests (run_id, complaint_type);
create index if not exists core.idx_core_created on requests (run_id, created_at);
create index if not exists reject.idx_reject_rule on requests (run_id, rule_id);
