import re
import sqlite3
from importlib import resources
from pathlib import Path

from explain_this import paths

_MIGRATION = re.compile(r"^(\d{4})_[\w-]+\.sql$")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None)  # autocommit; use explicit transactions
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 10000")  # parallel step writers
    return conn


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return None if row is None else str(row[0])


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def _current_version(conn: sqlite3.Connection) -> int:
    has_meta = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
    if not has_meta:
        return 0
    value = get_meta(conn, "schema_version")
    return int(value) if value else 0


def apply_script(conn: sqlite3.Connection, number: int, sql: str) -> None:
    """Run one migration and its version bump in a single transaction: all or nothing."""
    script = (
        f"BEGIN;\n{sql}\n"
        f"INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', '{number}');\nCOMMIT;"
    )
    try:
        conn.executescript(script)
    except sqlite3.Error:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def migrate(conn: sqlite3.Connection, package: str) -> int:
    files = sorted(
        (f for f in resources.files(package).iterdir() if _MIGRATION.match(f.name)), key=lambda f: f.name
    )
    version = _current_version(conn)
    for f in files:
        match = _MIGRATION.match(f.name)
        assert match is not None
        number = int(match.group(1))
        if number > version:
            apply_script(conn, number, f.read_text())
            version = number
    return version


def open_store(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    migrate(conn, "explain_this.store.migrations")
    return conn


def open_learner(path: Path | None = None) -> sqlite3.Connection:
    conn = connect(path or paths.learner_db_path())
    migrate(conn, "explain_this.store.learner_migrations")
    return conn
