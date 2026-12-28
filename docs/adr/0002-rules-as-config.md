# 0002 Rules are configuration, compiled to SQL

**Context.** The value of this repo is the rule set, and the reader has to be able to see what
each rule does without reading a pipeline.

**Decision.** `config/rules.yml` holds id, field, action, predicate and repair. The pipeline
compiles one `case when (<predicate>) then 1 else 0 end` per rule into a temporary table and
works from that: rejects are inserted first-match-wins, repairs are wrapped around the column
they touch, flags are concatenated onto the row.

**Alternatives rejected.** A Python function per rule (each rule becomes code, the registry
stops being reviewable in one screen). dbt-style SQL models per rule (a dependency, and the
rules would be spread over files).

**Consequences.** Predicates are repo-owned configuration and are interpolated into SQL; that is
acceptable because no user input reaches them, and the alternative - a rule DSL - is more
machinery than ten rules justify. Adding a rule is a config change plus a test fixture.
