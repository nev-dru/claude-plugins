import json
import sqlite3
from pathlib import Path

import pytest

from explain_this.adapters import AdaptReport
from explain_this.adapters.code import CodeAdapter, is_test_path
from explain_this.store.db import get_meta, open_store
from explain_this.store.queries import edges_of, node_by_key
from tests.repo_builder import build_repo


def adapt(name: str, tmp_path: Path) -> tuple[Path, sqlite3.Connection, AdaptReport]:
    repo = build_repo(name, tmp_path)
    conn = open_store(tmp_path / "store.db")
    report = CodeAdapter(repo).load(str(repo), conn)
    return repo, conn, report


def key_of(conn: sqlite3.Connection, prefix: str) -> str:
    row = conn.execute(
        "SELECT key FROM nodes WHERE key LIKE ? ORDER BY key LIMIT 1", (prefix + "%",)
    ).fetchone()
    assert row is not None, f"no node starting with {prefix}"
    return str(row[0])


def node(conn: sqlite3.Connection, prefix: str) -> sqlite3.Row:
    row = node_by_key(conn, key_of(conn, prefix))
    assert row is not None
    return row


def test_python_hunks_symbols_and_edges(tmp_path: Path) -> None:
    _, conn, report = adapt("py_shop", tmp_path)
    assert report.files["shop/pricing.py"] == 1
    hunk = node_by_key(conn, next(k for k in report.hunks if k.startswith("shop/pricing.py@")))
    assert hunk is not None and "def apply_discount" in hunk["body"]
    caller = node(conn, "shop/pricing.py::discounted_total@")
    callee = node(conn, "shop/pricing.py::apply_discount@")
    assert (caller["id"], callee["id"], "calls") in edges_of(conn, [caller["id"]], ["calls"], "out")
    test = node(conn, "tests/test_pricing.py::test_apply_discount@")
    assert (test["id"], callee["id"], "tests") in edges_of(conn, [test["id"]], ["tests"], "out")
    assert get_meta(conn, "indexed_head") == report.head


def test_unchanged_files_are_indexed_for_dependencies(tmp_path: Path) -> None:
    _, conn, _ = adapt("py_shop", tmp_path)
    assert node(conn, "shop/models.py::line_total@") is not None
    assert node(conn, "shop/api.py::handle_checkout@") is not None


def test_signature_change_is_flagged(tmp_path: Path) -> None:
    _, conn, report = adapt("py_shop", tmp_path)
    key = key_of(conn, "shop/checkout.py::checkout@")
    assert key in report.signature_changed
    row = node_by_key(conn, key)
    assert row is not None and json.loads(row["attrs"])["signature_changed"] is True


def test_deleted_file_becomes_old_side_hunk(tmp_path: Path) -> None:
    _, conn, report = adapt("py_shop", tmp_path)
    old = [k for k in report.hunks if k.startswith("old_notes.py@")]
    assert old
    row = node_by_key(conn, old[0])
    assert row is not None and json.loads(row["attrs"])["side"] == "old" and row["body"] == "LEGACY = True\n"


def test_go_tier_2(tmp_path: Path) -> None:
    _, conn, report = adapt("go_shop", tmp_path)
    assert report.files["discount.go"] == 2
    checkout = node(conn, "checkout.go::Checkout@")
    apply = node(conn, "discount.go::ApplyDiscount@")
    assert (checkout["id"], apply["id"], "calls") in edges_of(conn, [checkout["id"]], ["calls"], "out")


def test_typescript_tier_2_symbols(tmp_path: Path) -> None:
    _, conn, report = adapt("ts_shop", tmp_path)
    assert report.files["src/discount.ts"] == 2
    assert node(conn, "src/discount.ts::applyDiscount@") is not None


def test_sql_and_yaml_are_tier_3_hunks_only(tmp_path: Path) -> None:
    _, conn, report = adapt("sql_cfg", tmp_path)
    assert report.files == {"config.yaml": 3, "schema.sql": 3}
    hunk = node_by_key(conn, next(k for k in report.hunks if k.startswith("schema.sql@")))
    assert hunk is not None and "discount_percent" in hunk["body"]


def test_binary_and_huge_files_are_skipped(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    (repo / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\xff\xfe")
    (repo / "big.py").write_text("X = 1\n" * 200_000, encoding="utf-8")
    (repo / "latin1.py").write_bytes("caf\xe9 = 1\n".encode("latin-1"))
    conn = open_store(tmp_path / "store.db")
    report = CodeAdapter(repo).load(str(repo), conn)
    reasons = dict(report.skipped)
    assert reasons["logo.png"] == "binary"
    assert reasons["big.py"].startswith("too large")
    assert reasons["latin1.py"] == "not utf-8"


def test_readapt_unchanged_repo_is_stable(tmp_path: Path) -> None:
    repo, conn, first = adapt("py_shop", tmp_path)
    second = CodeAdapter(repo).load(str(repo), conn)
    assert sorted(first.hunks) == sorted(second.hunks)
    assert conn.execute("SELECT count(*) FROM nodes WHERE kind = 'file'").fetchone()[0] > 0


@pytest.mark.parametrize(
    "path,expected",
    [
        ("tests/test_pricing.py", True),
        ("shop/pricing_test.py", True),
        ("cart_test.go", True),
        ("src/a.test.ts", True),
        ("src/__tests__/a.ts", True),
        ("FooTest.java", True),
        ("shop/conftest.py", True),  # a reported flaw: test code, whatever folder it is in
        ("shop/pricing.py", False),
    ],
)
def test_is_test_path(path: str, expected: bool) -> None:
    assert is_test_path(path) is expected
