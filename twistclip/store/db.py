"""SQLite connection management.

Per-thread connections (SQLite objects are not safe across threads), WAL so a
reader never blocks the worker writing progress, and explicit transactions so a
partial write cannot leave a project in a state no code path can interpret.

This module owns no domain logic — see ``repo.py`` for the typed operations.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

_local = threading.local()


def now_ms() -> int:
    return int(time.time() * 1000)


def _tune(conn: sqlite3.Connection) -> None:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=8000")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")


def _path(db_path: str | Path | None) -> str:
    if db_path is not None:
        return str(db_path)
    from twistclip import settings

    return str(settings.get().db_path)


def connection(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Thread-local autocommit connection for ``db_path``."""
    path = _path(db_path)
    conns: dict[str, sqlite3.Connection] = getattr(_local, "conns", None) or {}
    _local.conns = conns
    conn = conns.get(path)
    if conn is None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=8.0)
        _tune(conn)
        conns[path] = conn
    return conn


@contextmanager
def transaction(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE … COMMIT, rolling back on any exception.

    IMMEDIATE rather than DEFERRED so a writer takes the lock up front instead of
    discovering a conflict mid-statement.
    """
    conn = connection(db_path)
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def migrate(db_path: str | Path | None = None) -> None:
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = connection(db_path)
    conn.executescript(schema)
    # Additive migrations for older databases.
    for stmt in (
        "ALTER TABLE brand_kits ADD COLUMN extras_json TEXT NOT NULL DEFAULT '{}'",
        "ALTER TABLE jobs ADD COLUMN owner_id TEXT",
        "ALTER TABLE jobs ADD COLUMN owner_pid INTEGER",
        "ALTER TABLE jobs ADD COLUMN heartbeat_at INTEGER",
        "ALTER TABLE renders ADD COLUMN intro_ms INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE renders ADD COLUMN outro_ms INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE clips ADD COLUMN post_json TEXT",
    ):
        try:
            conn.execute(stmt)
        except sqlite3.OperationalError:
            pass


def query(sql: str, params: Sequence[Any] = (), db_path: str | Path | None = None) -> list[sqlite3.Row]:
    return list(connection(db_path).execute(sql, tuple(params)).fetchall())


def query_one(sql: str, params: Sequence[Any] = (), db_path: str | Path | None = None) -> sqlite3.Row | None:
    return connection(db_path).execute(sql, tuple(params)).fetchone()


def execute(sql: str, params: Sequence[Any] = (), db_path: str | Path | None = None) -> int:
    cur = connection(db_path).execute(sql, tuple(params))
    return cur.rowcount


def close_all() -> None:
    """Drop this thread's connections. Used by tests and by ``cli doctor``."""
    conns: dict[str, sqlite3.Connection] = getattr(_local, "conns", None) or {}
    for conn in conns.values():
        try:
            conn.close()
        except sqlite3.Error:
            pass
    _local.conns = {}
