# 0005 The default window is a fortnight, not a month

**Context.** January 2025 is 348,241 rows. The first full refresh of that window took over two
minutes, most of it Socrata paging and the ten-case rule pass, which makes the repo awkward to
run and awkward to test.

**Decision.** The default window is 2025-01-01 to 2025-01-16: 189,455 rows, a refresh in about
90 s cold and 30 s with `--reuse`.

**Alternatives rejected.** Keeping the month and asking the reader to wait (a first run that
looks broken is a first run that gets abandoned). Sampling rows (the reconciliation is about
whole-window counts; a sample breaks the arithmetic the pack is built on).

**Consequences.** Every number in the README is for the fortnight. The window is one line of
config, and the README says what changes when it is widened.
