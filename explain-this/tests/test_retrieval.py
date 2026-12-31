import sqlite3
from pathlib import Path

from explain_this.adapters.code import CodeAdapter
from explain_this.retrieval import StepQuery, record_step_context, render_context, select_units
from explain_this.store.db import open_store
from tests.repo_builder import build_repo


def store(tmp_path: Path) -> sqlite3.Connection:
    repo = build_repo("py_shop", tmp_path)
    conn = open_store(tmp_path / "s.db")
    CodeAdapter(repo).load(str(repo), conn)
    return conn


def key(conn: sqlite3.Connection, prefix: str) -> str:
    return str(conn.execute("SELECT key FROM nodes WHERE key LIKE ? LIMIT 1", (prefix + "%",)).fetchone()[0])


def test_targets_and_mandatory_slots(tmp_path: Path) -> None:
    conn = store(tmp_path)
    checkout = key(conn, "shop/checkout.py::checkout@")
    sel = select_units(
        conn, StepQuery(step_id="s1", goal="checkout takes a discount", target_keys=[checkout])
    )
    keys = [p.key for p in sel.items]
    assert keys[0] == checkout and sel.items[0].reason == "target"
    caller = key(conn, "shop/api.py::handle_checkout@")
    assert (
        caller in keys
        and next(p for p in sel.items if p.key == caller).reason == "caller (signature changed)"
    )


def test_test_slot_for_target(tmp_path: Path) -> None:
    conn = store(tmp_path)
    apply = key(conn, "shop/pricing.py::apply_discount@")
    sel = select_units(conn, StepQuery(step_id="s1", goal="discount range", target_keys=[apply]))
    reasons = {p.reason for p in sel.items}
    assert "test" in reasons


def test_budget_is_respected_and_never_padded(tmp_path: Path) -> None:
    conn = store(tmp_path)
    apply = key(conn, "shop/pricing.py::apply_discount@")
    sel = select_units(conn, StepQuery(step_id="s1", goal="discount", target_keys=[apply]), budget_tokens=120)
    assert sel.tokens <= 120 and sel.items[0].key == apply
    assert len(sel.ranked_keys) >= len(sel.items)


def test_two_hop_items_render_as_signatures(tmp_path: Path) -> None:
    conn = store(tmp_path)
    discounted = key(conn, "shop/pricing.py::discounted_total@")
    sel = select_units(
        conn, StepQuery(step_id="s1", goal="total", target_keys=[discounted]), budget_tokens=20_000
    )
    sub = next((p for p in sel.items if p.key.startswith("shop/models.py::line_total@")), None)
    assert sub is not None and sub.depth == 2 and sub.render == "signature"


def test_render_and_record(tmp_path: Path) -> None:
    conn = store(tmp_path)
    apply = key(conn, "shop/pricing.py::apply_discount@")
    sel = select_units(conn, StepQuery(step_id="s1", goal="discount", target_keys=[apply]))
    text = render_context(conn, sel)
    assert text.index("def apply_discount") < len(text) // 2 + 1
    conn.execute("INSERT INTO lessons(slug, kind) VALUES ('l', 'code')")
    conn.execute("INSERT INTO lesson_steps(lesson_id, ord, step_key) VALUES (1, 1, 's1')")
    record_step_context(conn, 1, sel)
    assert conn.execute("SELECT count(*) FROM step_context").fetchone()[0] == len(sel.items)


def test_unknown_target_is_ignored(tmp_path: Path) -> None:
    conn = store(tmp_path)
    sel = select_units(conn, StepQuery(step_id="s1", goal="discount", target_keys=["missing@x:L1-1"]))
    assert all(p.key != "missing@x:L1-1" for p in sel.items)
