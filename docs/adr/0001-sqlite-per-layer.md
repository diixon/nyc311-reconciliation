# 0001 One SQLite file per layer, attached under a schema name

**Context.** The pack has to run with `git clone` and Python, no server, and the layer
boundary has to be visible in every query a reader checks.

**Decision.** `db.connect` attaches five files (`nyc311.raw.sqlite`, `...stg...`, `...core...`,
`...reject...`, `...audit...`) as schemas on one connection. Every statement names its layer.

**Alternatives rejected.** One file with prefixed table names (the boundary becomes a naming
convention nothing enforces). DuckDB (a fine engine, an extra dependency, and the dataset fits
in memory anyway). Postgres (a server to install for a repo whose point is reproducibility).

**Consequences.** SQLite cannot reference a table across attached databases, so there are no
foreign keys between layers; `verify.py` I1 and I4 carry that duty instead, and the pipeline
writes all layers in one transaction so a rejected row cannot outlive its staged row.
