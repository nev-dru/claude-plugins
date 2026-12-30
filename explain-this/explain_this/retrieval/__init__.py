"""Per-step unit selection, v1: seeds, 1-hop typed expansion, mandatory slots, hard budget."""

import json
import sqlite3
from dataclasses import dataclass, field
from typing import Literal

from explain_this.adapters.roles import file_role
from explain_this.store.queries import edges_of, fts_search, node_by_id, node_by_key
from explain_this.tokens import estimate

CODE_EDGES = ("calls", "imports", "defines", "tests", "inherits", "references", "contains")
EDGE_PRIORITY = {
    "defines": 1.0,
    "calls": 0.8,
    "inherits": 0.7,
    "references": 0.6,
    "tests": 0.6,
    "imports": 0.3,
    "contains": 0.3,
}


@dataclass(frozen=True)
class StepQuery:
    step_id: str
    goal: str
    target_keys: list[str]
    concept_terms: list[str] = field(default_factory=list[str])
    identifiers: list[str] = field(default_factory=list[str])
    prev_key_terms: list[str] = field(default_factory=list[str])
    definition_keys: list[str] = field(default_factory=list[str])


@dataclass(frozen=True)
class Picked:
    node_id: int
    key: str
    rank: int
    tokens: int
    depth: int
    render: Literal["full", "signature"]
    reason: str


@dataclass
class Selection:
    items: list[Picked]
    ranked_keys: list[str]
    tokens: int


@dataclass
class _Cand:
    node_id: int
    depth: int
    render: Literal["full", "signature"]
    reason: str
    mandatory: bool


def _text(row: sqlite3.Row, render: str) -> str:
    if render == "signature":
        return f"{row['path']}: {row['signature'] or row['name'] or row['key']}"
    return str(row["body"] or row["signature"] or "")


class _Collector:
    def __init__(self) -> None:
        self.order: list[_Cand] = []
        self.seen: set[int] = set()

    def add(
        self,
        node_id: int,
        depth: int,
        render: Literal["full", "signature"],
        reason: str,
        mandatory: bool = False,
    ) -> None:
        if node_id not in self.seen:
            self.seen.add(node_id)
            self.order.append(_Cand(node_id, depth, render, reason, mandatory))


def _ids(conn: sqlite3.Connection, keys: list[str]) -> list[int]:
    return [int(r["id"]) for k in keys if (r := node_by_key(conn, k)) is not None]


def _signature_changed(conn: sqlite3.Connection, node_id: int) -> bool:
    row = node_by_id(conn, node_id)
    return bool(row and json.loads(row["attrs"] or "{}").get("signature_changed"))


def _mandatory(
    conn: sqlite3.Connection, col: _Collector, targets: list[int], q: StepQuery, max_callers: int
) -> None:
    for t in targets:
        col.add(t, 0, "full", "target", mandatory=True)
    for d in _ids(conn, q.definition_keys):
        col.add(d, 1, "full", "definition", mandatory=True)
    enclosing = [e[1] for e in edges_of(conn, targets, ["contains"], "in")]
    for t in targets + enclosing:
        if _signature_changed(conn, t):
            for _, caller, _ in edges_of(conn, [t], ["calls"], "in")[:max_callers]:
                col.add(caller, 1, "full", "caller (signature changed)", mandatory=True)
    tests = edges_of(conn, targets + enclosing, ["tests"], "in")
    if tests:
        col.add(tests[0][1], 1, "full", "test", mandatory=True)


def _is_constant(conn: sqlite3.Connection, node_id: int) -> bool:
    row = node_by_id(conn, node_id)
    return row is not None and row["kind"] == "constant"


def _expand(conn: sqlite3.Connection, col: _Collector, targets: list[int], edges: tuple[str, ...]) -> None:
    hop1 = edges_of(conn, targets, [k for k in edges if k != "tests"], "out")
    # Rank decides what the budget keeps and what a lesson reads first: code says what a change does, so a
    # constant follows code that is linked the same way.
    hop1.sort(key=lambda e: (-EDGE_PRIORITY.get(e[2], 0.1), _is_constant(conn, e[1])))
    for _, dst, kind in hop1:
        col.add(dst, 1, "full", f"neighbour ({kind})")
    for _, dst, kind in edges_of(conn, [d for _, d, _ in hop1], ["calls", "references", "inherits"], "out"):
        col.add(dst, 2, "signature", f"2-hop ({kind})")


def select_units(
    conn: sqlite3.Connection,
    q: StepQuery,
    budget_tokens: int = 6000,
    edges: tuple[str, ...] = CODE_EDGES,
    max_callers: int = 3,
) -> Selection:
    targets = _ids(conn, q.target_keys)
    col = _Collector()
    _mandatory(conn, col, targets, q, max_callers)
    _expand(conn, col, targets, edges)
    query = " ".join([q.goal, *q.concept_terms, *q.identifiers, *q.prev_key_terms])
    for node_id in fts_search(conn, query, limit=50):
        col.add(node_id, 1, "full", "text match")
    return _fill(conn, col.order, budget_tokens)


def _fit(
    row: sqlite3.Row, cand: _Cand, room: int, anchor: bool
) -> tuple[Literal["full", "signature"], int] | None:
    """How a candidate goes into the prompt, or None to leave it out. The anchor is always full text;
    other mandatory slots shrink to their signature rather than being dropped."""
    full = estimate(_text(row, cand.render))
    if anchor or full <= room:
        return cand.render, full
    if cand.mandatory:
        return "signature", estimate(_text(row, "signature"))
    return None


def _fill(conn: sqlite3.Connection, order: list[_Cand], budget_tokens: int) -> Selection:
    items: list[Picked] = []
    ranked: list[str] = []
    used = 0
    for rank, cand in enumerate(order):
        row = node_by_id(conn, cand.node_id)
        if row is None:
            continue
        ranked.append(str(row["key"]))
        fit = _fit(row, cand, budget_tokens - used, anchor=cand.reason == "target" and not items)
        if fit is None:
            continue
        render, cost = fit
        used += cost
        items.append(Picked(cand.node_id, str(row["key"]), rank, cost, cand.depth, render, cand.reason))
    return Selection(items, ranked, used)


def _render_order(conn: sqlite3.Connection, items: list[Picked]) -> list[Picked]:
    """Anchor first, then callees before their callers (definitions before uses), then rank."""
    anchors = [p for p in items if p.reason == "target"]
    rest = [p for p in items if p.reason != "target"]
    ids = {p.node_id for p in rest}
    called = {dst for _, dst, _ in edges_of(conn, ids, ["calls"], "out") if dst in ids}
    rest.sort(key=lambda p: (p.depth, p.node_id not in called, p.rank))
    return anchors + rest


def render_context(conn: sqlite3.Connection, sel: Selection) -> str:
    parts: list[str] = []
    for p in _render_order(conn, sel.items):
        row = node_by_id(conn, p.node_id)
        if row is not None:
            parts.append(
                f"### {p.key} [{p.reason}; {file_role(str(row['path'] or ''))}]\n{_text(row, p.render)}"
            )
    return "\n\n".join(parts)


def record_step_context(conn: sqlite3.Connection, lesson_step_id: int, sel: Selection) -> None:
    conn.executemany(
        "INSERT INTO step_context(step_id, node_id, rank, tokens, depth, render, reason) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(lesson_step_id, p.node_id, p.rank, p.tokens, p.depth, p.render, p.reason) for p in sel.items],
    )
