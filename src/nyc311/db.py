"""Connection, writer lock and transaction boundary.

Isolation: SQLite has a single writer, and `BEGIN IMMEDIATE` takes the write lock before the
first read of the write phase. Two concurrent refreshes therefore serialise instead of
interleaving, which removes the lost-update anomaly a deferred transaction allows (read the
count, write the count, commit, while another process does the same). The file lock in front
of it exists so the second process fails fast with a message instead of waiting.
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import sqlite3
from pathlib import Path

LAYERS = ("raw", "stg", "core", "reject", "audit")


class RefreshLocked(RuntimeError):
    pass


@contextlib.contextmanager
def writer_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("w")
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            holder = lock_path.read_text(encoding="utf-8").strip() or "another process"
            raise RefreshLocked(
                f"a refresh is already running ({holder}); wait for it to finish, or remove "
                f"{lock_path} if you are certain the holder is dead"
            ) from exc
        handle.seek(0)
        handle.truncate()
        handle.write(f"pid {os.getpid()}")
        handle.flush()
        yield
    finally:
        fcntl.flock(handle, fcntl.LOCK_UN)
        handle.close()


def connect(database: Path, busy_timeout_ms: int) -> sqlite3.Connection:
    """SQLite has no schemas, so each layer is its own database file attached under a schema
    name. The layer boundary stays visible in every query (`raw.requests`), and a reader can
    open one layer without the others."""
    database.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(database, timeout=busy_timeout_ms / 1000, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("pragma foreign_keys = off")
    conn.execute(f"pragma busy_timeout = {int(busy_timeout_ms)}")
    for layer in LAYERS:
        path = database.parent / f"{database.stem}.{layer}.sqlite"
        conn.execute(f"attach database ? as {layer}", (str(path),))
        conn.execute(f"pragma {layer}.journal_mode = wal")
    return conn


@contextlib.contextmanager
def immediate(conn: sqlite3.Connection):
    """One write transaction that takes the write lock up front."""
    conn.execute("begin immediate")
    try:
        yield conn
    except BaseException:
        conn.execute("rollback")
        raise
    else:
        conn.execute("commit")


def apply_schema(conn: sqlite3.Connection, schema_sql: str) -> None:
    conn.executescript(schema_sql)
