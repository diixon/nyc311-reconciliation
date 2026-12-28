# 0004 Every KPI carries the statement that reproduces it

**Context.** The requirement is that a reader can take a number off the KPI sheet and reach the
rows behind it. A number without its definition is a rumour.

**Decision.** Each KPI is a dataclass with a numerator predicate, a denominator, a source table
and a generated drill statement. All three are written into `core.kpi` and printed on the KPI
sheet with the run id substituted, so the statement runs as-is.

**Alternatives rejected.** Documenting the definitions in the README only (drifts from the SQL
the first time someone edits a query). A semantic layer (right answer at ten times the size).

**Consequences.** A new KPI is a tuple in `kpi.py`. The sheet is wider, and that is the point.
