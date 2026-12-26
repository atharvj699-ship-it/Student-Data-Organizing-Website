"""SQLite access helpers.

* One connection per request (stored on flask.g).
* Connections run in autocommit mode; explicit write transactions use ``transaction()``
  which issues BEGIN IMMEDIATE, so concurrent writers are serialised by SQLite's write
  lock (this is what keeps GIT numbers unique under simultaneous registrations).
* The schema is applied with CREATE ... IF NOT EXISTS, so data survives restarts.
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path

from flask import current_app, g

SCHEMA_PATH = Path(__file__).resolve().parent / "database" / "schema.sql"


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=5, minutes=30))).isoformat(timespec="seconds")


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def apply_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))


def init_db(app) -> None:
    path = Path(app.config["DATABASE_PATH"])
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(str(path))
    try:
        apply_schema(conn)
    finally:
        conn.close()


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE_PATH"])
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection):
    """Run a block inside BEGIN IMMEDIATE ... COMMIT (ROLLBACK on any error)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
