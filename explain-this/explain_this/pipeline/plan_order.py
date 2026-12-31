"""Stage 3, plan order: concepts → ordered steps, in code. Cycles are cut at their weakest edge,
the graph is transitively reduced, then Kahn's algorithm picks by (earliest source position, smallest gap
since the last prerequisite, higher out-degree)."""

import sqlite3
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, replace

from explain_this.models import Concept, ConceptMap
from explain_this.store.queries import edges_of, node_by_id, node_by_key

Edge = tuple[str, str]  # (prerequisite, dependent)
Position = tuple[str, int]
_LAST: Position = ("￿", 0)


@dataclass(frozen=True)
class PlannedStep:
    id: str
    concept_id: str
    title: str
    goal: str
    introduces: list[str]
    uses: list[str]
    target_keys: list[str]


@dataclass
class Plan:
    steps: list[PlannedStep]
    cut_edges: list[Edge] = field(default_factory=list[Edge])
    against_source_order: list[Edge] = field(default_factory=list[Edge])
    uncovered_hunks: list[str] = field(default_factory=list[str])
    known: list[str] = field(default_factory=list[str])  # concepts earlier lessons taught: used, not planned

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def prereq_weights(cmap: ConceptMap) -> dict[Edge, float]:
    """Edge strength: confidence, plus 1 for parsed or human edges, so a cycle is cut at a guess first."""
    ids = {c.id for c in cmap.concepts}
    out: dict[Edge, float] = {}
    for c in cmap.concepts:
        for p in c.prerequisites:
            if p.concept_id in ids and p.concept_id != c.id:
                strength = p.confidence + (0.0 if p.origin == "inferred" else 1.0)
                out[(p.concept_id, c.id)] = max(strength, out.get((p.concept_id, c.id), 0.0))
    return out


def _adjacency(edges: set[Edge]) -> dict[str, set[str]]:
    adj: dict[str, set[str]] = {}
    for a, b in edges:
        adj.setdefault(a, set()).add(b)
    return adj


def _reach(start: str, adj: dict[str, set[str]]) -> set[str]:
    seen, todo = {start}, [start]
    while todo:
        for nxt in adj.get(todo.pop(), set()):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return seen


def _cycle_group(nodes: list[str], edges: set[Edge]) -> list[str] | None:
    """Some strongly connected group of two or more concepts, or None when the graph has no cycle."""
    adj = _adjacency(edges)
    reach = {n: _reach(n, adj) for n in nodes}
    for n in nodes:
        group = sorted(m for m in reach[n] if n in reach[m])
        if len(group) > 1:
            return group
    return None


def break_cycles(nodes: list[str], weights: dict[Edge, float]) -> tuple[set[Edge], list[Edge]]:
    edges, cut = set(weights), list[Edge]()
    while (group := _cycle_group(nodes, edges)) is not None:
        inside = [e for e in edges if e[0] in group and e[1] in group]
        weakest = min(inside, key=lambda e: (weights[e], e))
        edges.discard(weakest)
        cut.append(weakest)
    return edges, cut


def reduce_transitively(edges: set[Edge]) -> set[Edge]:
    kept = set(edges)
    for e in sorted(edges):
        if e[1] in _reach(e[0], _adjacency(kept - {e})):
            kept.discard(e)
    return kept


def _priority(
    c: str, order: list[str], direct: set[Edge], positions: dict[str, Position], depths: dict[str, int]
) -> tuple[int, Position, int, int, str]:
    placed = {n: i for i, n in enumerate(order)}
    pre = [placed[a] for a, b in direct if b == c and a in placed]
    gap = len(order) - max(pre) if pre else len(order) + 1
    out_degree = sum(1 for a, _ in direct if a == c)
    return depths.get(c, 2), positions.get(c, _LAST), gap, -out_degree, c


def order_concepts(
    ids: list[str],
    weights: dict[Edge, float],
    positions: dict[str, Position],
    depths: dict[str, int] | None = None,
) -> tuple[list[str], list[Edge], list[Edge]]:
    acyclic, cut = break_cycles(ids, weights)
    direct = reduce_transitively(acyclic)
    order: list[str] = []
    remaining = set(ids)
    while remaining:
        ready = [c for c in remaining if not any(b == c and a in remaining for a, b in acyclic)]
        nxt = min(ready, key=lambda c: _priority(c, order, direct, positions, depths or {}))
        order.append(nxt)
        remaining.discard(nxt)
    against = sorted(e for e in acyclic if positions.get(e[0], _LAST) > positions.get(e[1], _LAST))
    return order, cut, against


def _position(conn: sqlite3.Connection, concept: Concept) -> Position:
    rows = [node_by_key(conn, c.unit_id) for c in concept.citations]
    found = [(str(r["path"]), int(r["start_line"] or 0)) for r in rows if r is not None and r["path"]]
    return min(found) if found else _LAST


def _targets(conn: sqlite3.Connection, concept: Concept) -> list[str]:
    """The cited units, then the changed hunks inside any cited symbol."""
    keys = list(dict.fromkeys(c.unit_id for c in concept.citations))
    ids = [int(r["id"]) for k in keys if (r := node_by_key(conn, k)) is not None]
    for _, child, _ in edges_of(conn, ids, ["contains"], "out"):
        row = node_by_id(conn, child)
        if row is not None and row["kind"] == "hunk" and row["key"] not in keys:
            keys.append(str(row["key"]))
    return keys


def _loose_hunks(
    conn: sqlite3.Connection, covered: set[str], only: frozenset[str] | None
) -> list[sqlite3.Row]:
    """The change's hunks no concept cites, in the files `only` names when it is given."""
    rows = conn.execute("SELECT key, path FROM nodes WHERE kind = 'hunk' ORDER BY path, start_line")
    return [r for r in rows if r["key"] not in covered and (only is None or r["path"] in only)]


def _attach_hunks(
    conn: sqlite3.Connection, steps: list[PlannedStep], covered: set[str], only: frozenset[str] | None
) -> tuple[list[PlannedStep], list[str]]:
    """Hunks no concept cites (old code, lines outside symbols) join the first step on the same file."""
    paths = [
        {str(r["path"]) for k in s.target_keys if (r := node_by_key(conn, k)) is not None} for s in steps
    ]
    extra: dict[int, list[str]] = {}
    uncovered: list[str] = []
    for r in _loose_hunks(conn, covered, only):
        i = next((j for j, p in enumerate(paths) if r["path"] in p), None)
        if i is None:
            uncovered.append(str(r["key"]))
        else:
            extra.setdefault(i, []).append(str(r["key"]))
    return [replace(s, target_keys=s.target_keys + extra.get(i, [])) for i, s in enumerate(steps)], uncovered


_NAMED = 3  # more than this and the note names a few and counts the rest


def files_note(paths: list[str]) -> str | None:
    if not paths:
        return None
    if len(paths) <= _NAMED:
        return f"not in this lesson: changes in {', '.join(paths)}"
    shown = ", ".join(paths[:_NAMED])
    rest = len(paths) - _NAMED
    return (
        f"not in this lesson: changes in {len(paths)} files: {shown} and {rest} more (all in work/plan.json)"
    )


def uncovered_note(conn: sqlite3.Connection, plan: Plan) -> str | None:
    """Changed files the lesson leaves out, so the learner knows it is not the whole change."""
    paths = sorted({str(r["path"]) for k in plan.uncovered_hunks if (r := node_by_key(conn, k)) is not None})
    return files_note(paths)


def without_edges(cmap: ConceptMap, cut: list[Edge]) -> ConceptMap:
    """The concept map the lesson is taught and verified against: cycle edges cut by the plan are gone."""
    gone = set(cut)
    return ConceptMap(
        concepts=[
            c.model_copy(
                update={"prerequisites": [p for p in c.prerequisites if (p.concept_id, c.id) not in gone]}
            )
            for c in cmap.concepts
        ]
    )


def _known_needs(c: Concept, known: Sequence[str]) -> list[str]:
    needs = {p.concept_id for p in c.prerequisites}
    return [k for k in known if k in needs]


def plan_lesson(
    conn: sqlite3.Connection,
    cmap: ConceptMap,
    known: Sequence[str] = (),
    only: frozenset[str] | None = None,
) -> Plan:
    """`known` are ids of concepts earlier lessons taught, which a step may use; `only` limits the lesson to
    the change's hunks in these files."""
    weights = prereq_weights(cmap)
    positions = {c.id: _position(conn, c) for c in cmap.concepts}
    order, cut, against = order_concepts(
        [c.id for c in cmap.concepts], weights, positions, depths={c.id: c.depth for c in cmap.concepts}
    )
    kept = set(weights) - set(cut)
    by_id = cmap.by_id()
    steps: list[PlannedStep] = []
    for i, cid in enumerate(order):
        c = by_id[cid]
        uses = _known_needs(c, known) + [a for a in order[:i] if (a, cid) in kept]
        steps.append(
            PlannedStep(f"s{i + 1}", cid, c.name, f"{c.name}: {c.definition}", [cid], uses, _targets(conn, c))
        )
    covered = {k for s in steps for k in s.target_keys}
    steps, uncovered = _attach_hunks(conn, steps, covered, only)
    return Plan(steps, cut, against, uncovered, list(known))
