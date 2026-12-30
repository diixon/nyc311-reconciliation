# 0007 Continuous integration without the network

**Context.** The eight tests in this pack ran only on the machine that wrote it. They cover the
rule registry, the reconciliation and the second-writer guard, and they build their own SQLite
files; none of them touches Socrata.

**Decision.** `.github/workflows/ci.yml` runs ruff (E9 and F only) and `pytest` on every push to
main and every pull request, with the dependencies from `requirements.txt`. CI does not run
`make refresh`: that downloads 189k rows from the live API, and the window is fixed in config,
so it would prove nothing about the change under review.

**Alternatives rejected.** Running `make refresh` in CI, which puts a live network dependency in
front of every push and re-checks a window that has not changed. A container image for the pack,
which needs no service: SQLite ships with Python.

**Consequences.** CI proves the rules, the reconciliation and the guards. It does not prove that
the landing still works against the current API. That stays a `make refresh` on a machine, with
the eight invariants as the check.
