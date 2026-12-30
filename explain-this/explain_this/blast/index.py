"""The parts of the store a blast radius reads: every definition with the definition it is nested in, and
the lines a change touches."""

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from explain_this.adapters.git import ChangeSet
from explain_this.blast.model import SymbolRef


@dataclass(frozen=True)
class Node:
    id: int
    ref: SymbolRef
    end: int
    parent: int | None  # the definition this one is nested in
    signature: str
    attrs: dict[str, Any]

    def holds(self, line: int) -> bool:
        return self.ref.line <= line <= self.end


@dataclass
class Catalog:
    """Every definition in the index. A method's name is `Class.method`, as the adapter compares them."""

    nodes: dict[int, Node] = field(default_factory=dict[int, Node])
    by_path: dict[str, list[Node]] = field(default_factory=lambda: defaultdict[str, list[Node]](list))

    def nested_in(self, inner: int, outer: int) -> bool:
        seen = self.nodes.get(inner)
        while seen is not None and seen.parent is not None:
            if seen.parent == outer:
                return True
            seen = self.nodes.get(seen.parent)
        return False

    def children(self, node: Node) -> list[Node]:
        return [n for n in self.by_path[node.ref.path] if n.parent == node.id]


def _parent(row: sqlite3.Row, rows: list[sqlite3.Row]) -> sqlite3.Row | None:
    around = [
        r
        for r in rows
        if r["id"] != row["id"]
        and r["start_line"] <= row["start_line"]
        and r["end_line"] >= row["end_line"]
        and (r["start_line"], r["end_line"]) != (row["start_line"], row["end_line"])
    ]
    return min(around, key=lambda r: r["end_line"] - r["start_line"], default=None)


def load_catalog(conn: sqlite3.Connection) -> Catalog:
    rows = conn.execute(
        "SELECT id, key, path, name, kind, start_line, end_line, signature, attrs FROM nodes "
        "WHERE kind NOT IN ('file', 'hunk') AND layer = 'structure' AND path IS NOT NULL "
        "ORDER BY path, start_line, end_line DESC"
    ).fetchall()
    per_file: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for r in rows:
        per_file[r["path"]].append(r)
    catalog = Catalog()
    for path, group in per_file.items():
        for r in group:
            parent = _parent(r, group)
            name = f"{parent['name']}.{r['name']}" if parent is not None else str(r["name"])
            ref = SymbolRef(key=r["key"], path=path, name=name, kind=r["kind"], line=int(r["start_line"]))
            node = Node(
                int(r["id"]),
                ref,
                int(r["end_line"]),
                int(parent["id"]) if parent is not None else None,
                str(r["signature"] or ""),
                json.loads(r["attrs"] or "{}"),
            )
            catalog.nodes[node.id] = node
            catalog.by_path[path].append(node)
    return catalog


@dataclass(frozen=True)
class Touched:
    """The lines a change adds or rewrites (new side) and the lines it takes away (old side), by path."""

    new: dict[str, frozenset[int]]
    old: dict[str, frozenset[int]]
    paths: frozenset[str]

    def changed(self, path: str, first: int, last: int) -> bool:
        lines = self.new.get(path, frozenset())
        return any(line in lines for line in range(first, last + 1))


def touched(cs: ChangeSet) -> Touched:
    new: dict[str, set[int]] = defaultdict(set)
    old: dict[str, set[int]] = defaultdict(set)
    for h in cs.hunks:
        new[h.path].update(range(h.new_start, h.new_start + h.new_len))
        old[h.old_path].update(range(h.old_start, h.old_start + h.old_len))
    return Touched(
        {p: frozenset(v) for p, v in new.items()},
        {p: frozenset(v) for p, v in old.items()},
        frozenset([*cs.changed, *cs.deleted]),
    )


@dataclass(frozen=True)
class View:
    """What every part of the analysis reads."""

    conn: sqlite3.Connection
    cs: ChangeSet
    catalog: Catalog
    touched: Touched


def open_view(conn: sqlite3.Connection, cs: ChangeSet) -> View:
    return View(conn, cs, load_catalog(conn), touched(cs))
