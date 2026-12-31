import sqlite3
from pathlib import Path

import pytest

from explain_this.cli import main
from explain_this.store.db import open_store
from explain_this.store.queries import (
    NodeIn,
    add_edge,
    add_node,
    edges_of,
    fts_search,
    node_by_key,
    nodes_named,
    stats,
    upsert_source,
)


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    return open_store(tmp_path / "s.db")


def fn(key: str, name: str, body: str, path: str = "a.py") -> NodeIn:
    return NodeIn(
        layer="structure",
        kind="function",
        key=key,
        name=name,
        body=body,
        path=path,
        start_line=1,
        end_line=2,
        signature=f"def {name}()",
    )


def test_upsert_source_reports_change_and_clears_nodes(conn: sqlite3.Connection) -> None:
    sid, changed = upsert_source(conn, "repo_file", "a.py", "h1", "tags")
    assert changed
    add_node(conn, sid, fn("a.py::f@L1", "f", "return 1"))
    sid2, changed = upsert_source(conn, "repo_file", "a.py", "h1", "tags")
    assert (sid2, changed) == (sid, False)
    assert node_by_key(conn, "a.py::f@L1") is not None
    _, changed = upsert_source(conn, "repo_file", "a.py", "h2", "tags")
    assert changed
    assert node_by_key(conn, "a.py::f@L1") is None


def test_add_node_updates_on_same_key(conn: sqlite3.Connection) -> None:
    a = add_node(conn, None, fn("k", "f", "old"))
    b = add_node(conn, None, fn("k", "f", "new body"))
    assert a == b
    row = node_by_key(conn, "k")
    assert row is not None and row["body"] == "new body" and row["token_count"] == 2


def test_edges_and_neighbours(conn: sqlite3.Connection) -> None:
    a = add_node(conn, None, fn("a", "caller", "callee()"))
    b = add_node(conn, None, fn("b", "callee", "return 2"))
    add_edge(conn, a, b, "calls", "ts_name_match")
    add_edge(conn, a, b, "calls", "ts_name_match")  # duplicate ignored
    add_edge(conn, a, a, "calls", "ts_name_match")  # self-loop ignored
    assert edges_of(conn, [a], ["calls"], "out") == [(a, b, "calls")]
    assert edges_of(conn, [b], ["calls"], "in") == [(b, a, "calls")]


def test_fts_search_handles_identifiers_and_punctuation(conn: sqlite3.Connection) -> None:
    a = add_node(conn, None, fn("a", "apply_discount", "percent of total"))
    add_node(conn, None, fn("b", "line_total", "price times qty"))
    assert fts_search(conn, "apply_discount(total, 'x') -- why?")[0] == a
    assert fts_search(conn, "") == []
    assert fts_search(conn, "!!! ???") == []


def test_nodes_named(conn: sqlite3.Connection) -> None:
    add_node(conn, None, fn("a", "total", "x"))
    add_node(conn, None, fn("b", "total", "y", path="b.py"))
    assert sorted(r["key"] for r in nodes_named(conn, "total")) == ["a", "b"]


def test_inspect_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert main(["inspect", "--repo", str(repo), "--query", "anything"]) == 0
    out = capsys.readouterr().out
    assert "nodes: 0" in out and "query: anything" in out


def test_stats(conn: sqlite3.Connection) -> None:
    add_node(conn, None, fn("a", "f", "x"))
    assert stats(conn)["nodes"] == 1
