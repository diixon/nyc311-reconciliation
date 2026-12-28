# 0003 BEGIN IMMEDIATE plus a file lock

**Context.** A refresh is long (about 90 s cold) and a scheduled run can overlap a manual one.
SQLite allows one writer; two deferred transactions that read a count, write it and commit can
still lose an update.

**Decision.** The whole write phase runs inside `BEGIN IMMEDIATE`, which takes the write lock
before the first read, and an `flock` on `data/refresh.lock` fails the second process fast with
a message naming the holder.

**Alternatives rejected.** `busy_timeout` alone (the second writer waits silently for 90 s and
then writes a duplicate run). `PRAGMA locking_mode=EXCLUSIVE` (blocks readers too).

**Consequences.** A second refresh exits non-zero with a message that says what to do. The lock
file is advisory: `rm data/refresh.lock` clears a stale holder, and the README says so.
