"""Which code units the index links to which.

Intent: "Match only within a language family, follow imports where the language
allows, mark name-only matches as possible, and never link product code to a test."

Fixtures: `reach_shop`, a small shop with a Python package, a TypeScript and JavaScript page and a Go server,
which reuse names across languages and between product code and tests the way real projects do, and
`py_shop`, the shop the retrieval report measures."""

import sqlite3
from pathlib import Path

import pytest

from explain_this.adapters.code import CodeAdapter
from explain_this.retrieval import StepQuery, select_units
from explain_this.store.db import open_store
from explain_this.store.queries import add_edge, node_by_key
from tests.repo_builder import build_repo

Link = tuple[str, str, str, float]  # (kind, target key, method, confidence)
_USES = ("calls", "references", "inherits", "tests")
_FAMILY = {".py": "python", ".js": "javascript", ".ts": "javascript", ".go": "go"}


@pytest.fixture
def shop(tmp_path: Path) -> tuple[Path, sqlite3.Connection]:
    repo = build_repo("reach_shop", tmp_path)
    conn = open_store(tmp_path / "store.db")
    CodeAdapter(repo).load(str(repo), conn)
    return repo, conn


def links_from(conn: sqlite3.Connection, key: str) -> list[Link]:
    """Every call, reference and base class recorded for one definition."""
    rows = conn.execute(
        "SELECT e.kind, d.key, e.method, e.confidence FROM edges e JOIN nodes s ON s.id = e.src "
        "JOIN nodes d ON d.id = e.dst WHERE s.key = ? AND e.kind IN ('calls', 'references', 'inherits') "
        "ORDER BY e.kind, d.key",
        (key,),
    )
    return [(str(kind), str(dst), str(method), float(confidence)) for kind, dst, method, confidence in rows]


def joined_paths(conn: sqlite3.Connection) -> set[tuple[str, str]]:
    """(using file, used file) of every link between two files, changed-line units included."""
    rows = conn.execute(
        "SELECT DISTINCT s.path, d.path FROM edges e JOIN nodes s ON s.id = e.src "
        "JOIN nodes d ON d.id = e.dst "
        f"WHERE e.kind IN ({','.join('?' * len(_USES))}) AND s.path != d.path",
        _USES,
    )
    return {(str(src), str(dst)) for src, dst in rows}


def _is_test(path: str) -> bool:
    return path.startswith("tests/") or path.endswith("_test.go")


def test_no_link_joins_two_languages(shop: tuple[Path, sqlite3.Connection]) -> None:
    """`shop/report.py` calls Python's own `list`; the only definition of that name is in `web/cart.js`."""
    _, conn = shop
    crossing = {
        (src, dst)
        for src, dst in joined_paths(conn)
        if _FAMILY[Path(src).suffix] != _FAMILY[Path(dst).suffix]
    }
    assert crossing == set()


def test_product_code_never_links_to_a_test(shop: tuple[Path, sqlite3.Connection]) -> None:
    """`shop/report.py` calls `subprocess.run` and `order.refund()`; `tests/helpers.py` defines `run` and
    `refund`."""
    _, conn = shop
    into_tests = {(src, dst) for src, dst in joined_paths(conn) if not _is_test(src) and _is_test(dst)}
    assert into_tests == set()


def test_a_name_only_match_is_possible(shop: tuple[Path, sqlite3.Connection]) -> None:
    """`refund_all(orders)` calls `order.refund()` on a value whose type nothing in the file gives."""
    _, conn = shop
    assert links_from(conn, "shop/report.py::refund_all@L10") == [
        ("calls", "shop/orders.py::refund@L6", "ast_name_match", 0.5)
    ]


def test_python_imports_are_followed(shop: tuple[Path, sqlite3.Connection]) -> None:
    """`shop/invoice.py` does `from shop import pricing` and calls three functions through the module."""
    _, conn = shop
    assert links_from(conn, "shop/invoice.py::invoice_total@L4") == [
        ("calls", "shop/pricing.py::apply_discount@L19", "ast_resolved", 1.0),
        ("calls", "shop/pricing.py::total@L15", "ast_resolved", 1.0),
        ("calls", "shop/pricing.py::with_tax@L30", "ast_resolved", 1.0),
    ]


def test_typescript_imports_are_followed(shop: tuple[Path, sqlite3.Connection]) -> None:
    """`web/src/checkout.ts` imports `cartTotal` from `./cart`; `web/src/admin.ts` defines another
    `cartTotal`, which the import rules out."""
    _, conn = shop
    assert links_from(conn, "web/src/checkout.ts::pay@L4") == [
        ("calls", "web/cart.js::list@L1", "ts_resolved", 1.0),
        ("calls", "web/src/cart.ts::cartTotal@L7", "ts_resolved", 1.0),
    ]


def test_go_imports_are_followed(shop: tuple[Path, sqlite3.Connection]) -> None:
    """`server/main.go` imports `example.com/shop/pricing`, the module path `server/go.mod` declares."""
    _, conn = shop
    assert links_from(conn, "server/main.go::main@L9") == [
        ("calls", "server/pricing/pricing.go::Total@L4", "ts_resolved", 1.0)
    ]


def test_loading_again_drops_a_link_an_earlier_index_made(shop: tuple[Path, sqlite3.Connection]) -> None:
    """A store indexed before the repair holds links such as Python's `list` to `web/cart.js::list`,
    marked certain. Indexing the same repository again must not keep them."""
    repo, conn = shop
    rows, js_list = node_by_key(conn, "shop/report.py::rows@L6"), node_by_key(conn, "web/cart.js::list@L1")
    assert rows is not None and js_list is not None
    add_edge(conn, int(rows["id"]), int(js_list["id"]), "calls", "ts", 1.0)
    conn.commit()
    CodeAdapter(repo).load(str(repo), conn)
    assert links_from(conn, "shop/report.py::rows@L6") == []


def test_lesson_context_for_a_change_leads_with_its_code(tmp_path: Path) -> None:
    """The discount change in `py_shop` adds `MAX_DISCOUNT_PERCENT` above the two functions it is for. The
    index now holds module constants, and the retrieval report's overview question scores the first unit
    after the change itself: that stays a function, with the constant after both."""
    repo = build_repo("py_shop", tmp_path)
    conn = open_store(tmp_path / "store.db")
    CodeAdapter(repo).load(str(repo), conn)
    change = conn.execute("SELECT key FROM nodes WHERE kind = 'hunk' AND path = 'shop/pricing.py'").fetchall()
    assert len(change) == 1
    query = StepQuery(step_id="s1", goal="overview of the discount change", target_keys=[str(change[0][0])])
    assert [p.key for p in select_units(conn, query).items if p.reason == "neighbour (defines)"] == [
        "shop/pricing.py::apply_discount@L6",
        "shop/pricing.py::discounted_total@L12",
        "shop/pricing.py::MAX_DISCOUNT_PERCENT@L3",
    ]
