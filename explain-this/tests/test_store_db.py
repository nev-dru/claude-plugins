"""The project store and the learner store on disk.

Intent: "A small numbered-migration system manages the schema", which holds the seeded edge kinds, full-text
search over names and bodies, and edges that go when their source file goes."""

import sqlite3
from importlib import resources
from pathlib import Path

import pytest

from explain_this import paths
from explain_this.store.db import get_meta, open_learner, open_store, set_meta


def newest_store_migration() -> str:
    """The number the newest store migration file is named by, which is the version a new store reaches."""
    files = resources.files("explain_this.store.migrations").iterdir()
    return str(max(int(f.name[:4]) for f in files if f.name.endswith(".sql")))


def test_paths_respect_env(_explain_home: Path, tmp_path: Path) -> None:
    assert paths.data_home() == _explain_home
    assert paths.learner_db_path() == _explain_home / "learner.db"
    repo = tmp_path / "My Repo"
    repo.mkdir()
    pid = paths.project_id(repo)
    assert pid.startswith("my-repo-") and len(pid) == len("my-repo-") + 8
    assert paths.store_path(repo) == _explain_home / "projects" / pid / "store.db"


def test_migrate_is_idempotent(tmp_path: Path) -> None:
    """A migration that ran twice would fail on its `ALTER TABLE` or `CREATE TABLE`."""
    db = tmp_path / "s.db"
    conn = open_store(db)
    assert get_meta(conn, "schema_version") == newest_store_migration()
    conn.close()
    conn = open_store(db)
    assert get_meta(conn, "schema_version") == newest_store_migration()


def test_store_has_seeded_edge_kinds_and_fts(tmp_path: Path) -> None:
    conn = open_store(tmp_path / "s.db")
    kinds = {r[0] for r in conn.execute("SELECT kind FROM edge_kinds")}
    assert {
        "contains",
        "calls",
        "imports",
        "inherits",
        "references",
        "tests",
        "defines",
        "prereq_of",
        "warns_about",
        "related",
    } <= kinds
    conn.execute(
        "INSERT INTO nodes(layer, kind, key, name, body, method) "
        "VALUES ('structure','function','k1','apply_discount','return total','det')"
    )
    hits = conn.execute("SELECT rowid FROM nodes_fts WHERE nodes_fts MATCH 'apply_discount'").fetchall()
    assert len(hits) == 1
    tri = conn.execute("SELECT rowid FROM names_tri WHERE names_tri MATCH 'disc'").fetchall()
    assert len(tri) == 1


def test_deleting_a_source_cascades(tmp_path: Path) -> None:
    conn = open_store(tmp_path / "s.db")
    conn.execute("INSERT INTO sources(kind, uri, content_hash) VALUES ('repo_file','a.py','h')")
    sid = conn.execute("SELECT id FROM sources").fetchone()[0]
    for key in ("a", "b"):
        conn.execute(
            "INSERT INTO nodes(source_id, layer, kind, key, method) "
            "VALUES (?, 'structure', 'function', ?, 'det')",
            (sid, key),
        )
    a, b = (r[0] for r in conn.execute("SELECT id FROM nodes ORDER BY key"))
    conn.execute("INSERT INTO edges(src, dst, kind, method) VALUES (?, ?, 'calls', 'ts_name_match')", (a, b))
    conn.execute("DELETE FROM sources WHERE id = ?", (sid,))
    assert conn.execute("SELECT count(*) FROM edges").fetchone()[0] == 0


def test_store_rejects_unknown_edge_kind(tmp_path: Path) -> None:
    conn = open_store(tmp_path / "s.db")
    for key in ("a", "b"):
        conn.execute(
            "INSERT INTO nodes(layer, kind, key, method) VALUES ('structure','function',?, 'det')", (key,)
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO edges(src, dst, kind, method) VALUES (1, 2, 'nonsense', 'x')")


def test_failed_migration_leaves_previous_version(tmp_path: Path) -> None:
    from explain_this.store import db

    conn = db.connect(tmp_path / "s.db")
    with pytest.raises(sqlite3.OperationalError):
        db.apply_script(conn, 1, "CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT); CREATE TABLE broken(;")
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'meta'").fetchone()


def test_learner_db_tables(_explain_home: Path) -> None:
    conn = open_learner()
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {
        "events",
        "answers",
        "review_items",
        "fsrs_state",
        "question_ratings",
        "question_exemplars",
        "meta",
    } <= names
    set_meta(conn, "x", "1")
    assert get_meta(conn, "x") == "1"
