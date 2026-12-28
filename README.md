# NYC 311 reconciliation pack

New York City's 311 service requests are public, large and genuinely dirty. This pack lands
them, cleans them into typed layers, records every row it refused or changed, and proves the
counts reconcile between layers. The workbook is the deliverable a non-engineer opens; the
audit trail is the deliverable an engineer checks.

Run against the live Socrata API on 2026-12-28, window 2025-01-01 to 2025-01-16:
**189,455 rows** landed across 4 pages, 189,455 staged, 189,455 typed, 0 rejected,
14 repaired, 530 flagged, 0 duplicate keys. All eight invariants pass.

## One command

```bash
make refresh        # or: PYTHONPATH=src python3 -m nyc311 refresh
```

That lands the window, rebuilds every layer, writes `reports/nyc311-weekly.xlsx` and prints
the run summary with the invariant results. `make test`, `make verify`, `make kpi`, `make bench`
do what they say. `make reuse` rebuilds the layers from the last landing without downloading
again (about 30 s instead of 90 s).

## The layers

| Layer | File | What it holds |
| --- | --- | --- |
| `raw.requests` | `data/nyc311.raw.sqlite` | the record exactly as the API returned it, plus the page it came from |
| `stg.requests` | `data/nyc311.stg.sqlite` | parsed, still text, no typing decisions made |
| `core.requests` | `data/nyc311.core.sqlite` | typed, repaired, one row per `unique_key`, with the rule ids that touched it |
| `reject.requests` | `data/nyc311.reject.sqlite` | rows that could not be trusted, with the rule, the field and the observed value |
| `audit.run`, `audit.page` | `data/nyc311.audit.sqlite` | counts per layer per run, and a sha256 per landed page |

## The rules, and the dirt they answer

Ten rules in `config/rules.yml`. The registry is the documentation; this is the summary.

| Rule | Field | Action | The dirt in this dataset |
| --- | --- | --- | --- |
| R01 | `unique_key` | reject | the identity of the request; a row without one cannot be reconciled to anything |
| R02 | `created_at` | reject | Socrata returns `2025-01-01T00:00:00.000`; anything that is not a timestamp is refused rather than silently nulled |
| R03 | `created_at` | reject | outside the configured window; the API filter should prevent it, the rule proves it |
| R04 | `closed_at` | repair | a close before the create. 14 rows in this window. The close time is discarded and the row is flagged |
| R05 | `borough` | repair | misspellings and agency placeholders become `Unspecified`; 0 rows in this window |
| R06 | `incident_zip` | repair | `N/A`, `00000`, four digits. The ZIP is nulled so it cannot be joined to geography by accident |
| R07 | `latitude`/`longitude` | repair | coordinates outside the New York bounding box; both halves go together |
| R08 | `status` | flag | `Closed` with no close time is a real state here, not an error: 530 rows |
| R09 | `agency` | repair | mixed case across years; normalised to upper |
| R10 | `complaint_type` | repair | leading and trailing whitespace splits one complaint type into two groups |

**Zero rows were rejected in this window, and that is a finding, not an omission.** The reject
rules guard identity and time, and NYC 311 is well behaved on both: `unique_key` and
`created_date` are always present and always parseable. The dirt is in the fields that are
repaired or flagged, which is why the Exceptions sheet has two halves: rows refused, and rows
kept but changed.

## Reconciling, and how to check it

`python3 -m nyc311 verify` runs eight invariants and exits non-zero if one fails:

| Id | Claim |
| --- | --- |
| I1 | every landed row is staged once |
| I2 | staged rows = typed + rejected + duplicate keys collapsed |
| I3 | `core` is unique on `unique_key` |
| I4 | every rejected row points at a staged row of the same run |
| I5 | no typed row breaks a domain constraint (borough, close before create, bounding box, ZIP shape) |
| I6 | the borough breakdown adds up to the typed total |
| I7 | every KPI has a numerator |
| I8 | the pages landed the row count they reported |

They are queries, not assertions in prose, and they run in the same suite as the tests
(`tests/test_reconcile.py` builds seven hand-written rows that each trip one rule).

## Tracing a number on the KPI sheet

Each KPI row carries its own drill statement with the run id substituted. The KPI sheet
prints it in the last column; copy it into `sqlite3 data/nyc311.core.sqlite` and you get the
count the sheet shows. From this run:

| KPI | Value | Numerator / denominator |
| --- | --- | --- |
| Requests in the window | 189,455 | 189,455 / 189,455 |
| Closed at least once | 99.26% | 188,051 / 189,455 |
| Still open at refresh time | 0.74% | 1,404 / 189,455 |
| Has usable coordinates | 99.19% | 187,926 / 189,455 |
| Has a five-digit ZIP | 99.40% | 188,326 / 189,455 |
| Borough is one of the five | 99.96% | 189,371 / 189,455 |
| Heat and hot water complaints | 17.40% | 32,956 / 189,455 |
| Rows the pipeline repaired | 0.01% | 14 / 189,455 |
| Rows the pipeline flagged | 0.28% | 530 / 189,455 |

## Measured performance

Cold refresh of 189,455 rows on 8 vCPU, SQLite 3.37, warm page cache:

| Step | Time |
| --- | --- |
| Land (4 pages, Socrata) | 78 s (89.6 s total cold refresh minus the four measured steps below) |
| Stage (JSON to typed text) | 4.85 s |
| Rules (10 predicates, rejects, repairs, dedupe) | 5.77 s |
| KPI | 0.41 s |
| Workbook | 0.14 s |

Query latency, 25 iterations (`make bench`):

| Statement | p50 | p95 | p99 |
| --- | --- | --- | --- |
| Six KPI drill statements | 214.12 ms | 234.59 ms | 1337.60 ms |
| Borough breakdown | 8.38 ms | 8.51 ms | 8.67 ms |
| Exceptions by rule | 0.00 ms | 0.06 ms | 0.33 ms |
| Reconciliation counts (raw, staged, typed) | 13.12 ms | 15.95 ms | 89.00 ms |

The KPI p99 is 6x its p50 because SQLite checkpoints the WAL while those statements run. The
number is left in rather than hidden: it is the cost of `core.requests` being a real table with
three indexes and not a view.

## Design decisions

Short records in `docs/adr/`:

- **0001** one SQLite file per layer, attached under a schema name
- **0002** rules are configuration, compiled to SQL
- **0003** `BEGIN IMMEDIATE` plus a file lock
- **0004** every KPI carries the statement that reproduces it
- **0005** the default window is a fortnight, not a month
- **0006** paging without an explicit `$order`

Two that matter for review:

**Isolation.** The write phase runs inside `BEGIN IMMEDIATE`, which takes SQLite's write lock
before the first read. That removes the lost-update anomaly a deferred transaction allows when
two refreshes read the same counts and write them back. A second process is stopped earlier
still by an `flock` on `data/refresh.lock`, which fails with the holder's pid instead of
waiting 90 s. `tests/test_reconcile.py` asserts the second writer is refused.

**Security.** Every query is parameterised except the rule predicates, which come from
`config/rules.yml` and are part of the repository, never from the API. There is no `SELECT *`
anywhere in the code or the SQL. The optional Socrata app token is read from an environment
variable, never written to a file, and never logged.

## Limitations

- **The window is fixed in config.** A refresh means the same window, not "the last N days".
  Widening it works, and multiplies the run time by the row count.
- **Socrata can edit a record after it was landed.** This window was stable across the runs in
  this session (0 duplicate keys, I8 clean), but a record amended later would show up as a new
  row on the next refresh, not as an update. There is no merge/upsert path: each refresh is a
  new run with its own counts.
- **No explicit `$order`.** See ADR 0006: deterministic paging cost a full server-side sort.
  The pipeline measures the consequence (duplicate keys, page counts) instead of assuming it away.
- **`closed_at < created_at` is repaired, not investigated.** 14 rows in this window. The
  repair keeps the row usable; it does not tell you why the city's system recorded it that way.
- **The workbook is generated, not styled by hand.** Column widths are set, print layout is
  landscape and fit-to-width, and that is the limit of the effort spent on it.
