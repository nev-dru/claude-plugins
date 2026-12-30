"""Stage 2, concept map: changed code → concepts with verified citations and prerequisites.
Prerequisites from code structure (calls, references, inheritance, imports) are `parsed`; the model's are
`inferred`. Large changes are split by top-level directory and merged by concept id."""

import json
import math
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from explain_this.adapters.roles import file_role
from explain_this.config import PipelineConfig
from explain_this.llm import Caller, repair_request
from explain_this.models import Concept, ConceptMap, PrereqEdge
from explain_this.pipeline.intake import Brief
from explain_this.store.queries import edges_of, node_by_id, node_by_key
from explain_this.tokens import estimate
from explain_this.verify.core_rules import citation_problem

STAGE = "concept_map"
_DEP_EDGES = ("calls", "references", "inherits", "imports")


@dataclass(frozen=True)
class Unit:
    key: str
    path: str
    start_line: int
    label: str
    text: str

    def render(self) -> str:
        where = f"{self.label} in {file_role(self.path)}, {self.path}:{self.start_line}"
        return f"### {self.key}  ({where})\n{self.text}"


def _symbols(conn: sqlite3.Connection, hunk_id: int) -> list[sqlite3.Row]:
    """The symbols a new-side hunk changes: its smallest enclosing symbol and any it defines."""
    ids = [e[1] for e in edges_of(conn, [hunk_id], ["contains"], "in")]
    ids += [e[1] for e in edges_of(conn, [hunk_id], ["defines"], "out")]
    rows = [node_by_id(conn, i) for i in ids]
    return [r for r in rows if r is not None and r["kind"] not in ("file", "hunk")]


def change_units(conn: sqlite3.Connection) -> list[Unit]:
    """What the concept map sees: changed symbols in full, changed lines outside any symbol, and old code."""
    out: dict[str, Unit] = {}
    rows = conn.execute(
        "SELECT id, key, path, start_line, body, attrs FROM nodes WHERE kind = 'hunk' "
        "ORDER BY path, start_line"
    ).fetchall()
    for h in rows:
        old = json.loads(h["attrs"] or "{}").get("side") == "old"
        symbols = [] if old else _symbols(conn, int(h["id"]))
        if not symbols:
            label = "old code, replaced or removed" if old else "new code"
            out.setdefault(h["key"], Unit(h["key"], h["path"], int(h["start_line"]), label, h["body"] or ""))
        for s in symbols:
            unit = Unit(s["key"], s["path"], int(s["start_line"]), f"changed {s['kind']}", s["body"] or "")
            out.setdefault(s["key"], unit)
    return list(out.values())


class _Packer:
    """Fills groups in order; starts a new one when the next cost would pass the budget."""

    def __init__(self, budget: int) -> None:
        self.budget = budget
        self.out: list[list[Unit]] = [[]]
        self.used = 0

    def make_room(self, cost: int) -> None:
        if self.out[-1] and self.used + cost > self.budget:
            self.out.append([])
            self.used = 0

    def add(self, u: Unit) -> None:
        cost = estimate(u.render())
        self.make_room(cost)
        self.out[-1].append(u)
        self.used += cost


def clusters(units: list[Unit], budget: int) -> list[list[Unit]]:
    """Units packed in order into groups under the token budget; a directory stays together where it fits."""
    groups: dict[str, list[Unit]] = {}
    for u in units:
        groups.setdefault(u.path.split("/", 1)[0], []).append(u)
    packer = _Packer(budget)
    for group in groups.values():
        packer.make_room(sum(estimate(u.render()) for u in group))
        for u in group:
            packer.add(u)
    return [c for c in packer.out if c]


def _taught_section(taught: Sequence[Concept]) -> list[str]:
    if not taught:
        return []
    return [
        "# Already taught, by earlier lessons on other areas of this change",
        "Don't return any of these. When a concept of yours builds on one, give that one's id in "
        "`prerequisites`.",
        *(f"- {c.id}: {c.name}. {c.definition}" for c in taught),
        "",
    ]


def _request(brief: Brief, units: list[Unit], max_concepts: int, taught: Sequence[Concept]) -> str:
    return "\n".join(
        [
            brief.render(),
            f"# Size\nReturn at most {max_concepts} concepts.\n",
            *_taught_section(taught),
            "# Changed code (cite only these unit ids; quote exactly)",
            *(u.render() for u in units),
        ]
    )


def citation_errors(conn: sqlite3.Connection, cmap: ConceptMap) -> list[str]:
    out = [f"concept {c.id} has no citation" for c in cmap.concepts if not c.citations]
    for c in cmap.concepts:
        out += [
            f"concept {c.id} citation {i + 1}: {p}"
            for i, ci in enumerate(c.citations)
            if (p := citation_problem(conn, ci)) is not None
        ]
    return out


def _ask_with_repair(caller: Caller, conn: sqlite3.Connection, user: str) -> ConceptMap:
    cmap = caller.ask(STAGE, user, ConceptMap)
    errors = citation_errors(conn, cmap)
    if not errors:
        return cmap
    fix = repair_request(user, cmap.model_dump_json(), errors, "concept map")
    return caller.ask(STAGE, fix, ConceptMap)


def _union(a: list[PrereqEdge], b: list[PrereqEdge]) -> list[PrereqEdge]:
    seen = {p.concept_id for p in a}
    return a + [p for p in b if p.concept_id not in seen]


def merge_maps(maps: list[ConceptMap]) -> ConceptMap:
    merged: dict[str, Concept] = {}
    for m in maps:
        for c in m.concepts:
            prev = merged.get(c.id)
            merged[c.id] = (
                c
                if prev is None
                else prev.model_copy(
                    update={
                        "surface_terms": list(dict.fromkeys([*prev.surface_terms, *c.surface_terms])),
                        "citations": list(dict.fromkeys([*prev.citations, *c.citations])),
                        "prerequisites": _union(prev.prerequisites, c.prerequisites),
                    }
                )
            )
    return ConceptMap(concepts=list(merged.values()))


def _as_inferred(cmap: ConceptMap) -> ConceptMap:
    """Only code structure may say `parsed`."""
    return ConceptMap(
        concepts=[
            c.model_copy(
                update={
                    "prerequisites": [p.model_copy(update={"origin": "inferred"}) for p in c.prerequisites]
                }
            )
            for c in cmap.concepts
        ]
    )


def without_taught(cmap: ConceptMap, taught: Sequence[Concept]) -> ConceptMap:
    """The concepts no earlier lesson taught, by id or by name; what needed a repeated one needs the taught
    one. A model that returns only repeats found nothing new here, so its answer is taught as it is."""
    by_name = {c.name.lower(): c.id for c in taught}
    known = {c.id for c in taught}
    same = {c.id: by_name.get(c.name.lower(), c.id) for c in cmap.concepts}
    new = [c for c in cmap.concepts if same[c.id] not in known]
    if not new:
        return cmap
    return ConceptMap(
        concepts=[
            c.model_copy(
                update={
                    "prerequisites": [
                        p.model_copy(update={"concept_id": same.get(p.concept_id, p.concept_id)})
                        for p in c.prerequisites
                    ]
                }
            )
            for c in new
        ]
    )


def drop_uncited(
    conn: sqlite3.Connection, cmap: ConceptMap, taught: frozenset[str] = frozenset()
) -> tuple[ConceptMap, list[str]]:
    notes: list[str] = []
    kept: list[Concept] = []
    for c in cmap.concepts:
        good = [ci for ci in c.citations if citation_problem(conn, ci) is None]
        if not good:
            notes.append(f"dropped concept {c.id}: no citation could be verified")
            continue
        if len(good) < len(c.citations):
            notes.append(f"concept {c.id}: dropped {len(c.citations) - len(good)} unverifiable citation(s)")
        kept.append(c.model_copy(update={"citations": good}))
    ids = {c.id for c in kept} | taught
    kept = [
        c.model_copy(update={"prerequisites": [p for p in c.prerequisites if p.concept_id in ids - {c.id}]})
        for c in kept
    ]
    return ConceptMap(concepts=kept), notes


def _cited_nodes(conn: sqlite3.Connection, concept: Concept) -> set[int]:
    """The nodes a concept cites, plus the symbols around any cited hunk."""
    rows = [r for ci in concept.citations if (r := node_by_key(conn, ci.unit_id)) is not None]
    hunks = [int(r["id"]) for r in rows if r["kind"] == "hunk"]
    return {int(r["id"]) for r in rows} | {e[1] for e in edges_of(conn, hunks, ["contains"], "in")}


def _needs(conn: sqlite3.Connection, cmap: ConceptMap) -> dict[str, set[str]]:
    """For each concept, the other concepts whose cited code its cited code depends on."""
    nodes = {c.id: _cited_nodes(conn, c) for c in cmap.concepts}
    needs: dict[str, set[str]] = {}
    for b, ids in nodes.items():
        reached = {e[1] for e in edges_of(conn, ids, _DEP_EDGES, "out")}
        needs[b] = {a for a, a_ids in nodes.items() if a != b and reached & a_ids}
    return needs


def _with_taught(cmap: ConceptMap, taught: Sequence[Concept]) -> ConceptMap:
    ids = {c.id for c in cmap.concepts}
    return ConceptMap(concepts=[*(c for c in taught if c.id not in ids), *cmap.concepts])


def add_parsed_prereqs(
    conn: sqlite3.Connection, cmap: ConceptMap, taught: Sequence[Concept] = ()
) -> ConceptMap:
    """B needs A when B's cited code calls, references, inherits or imports A's. A may
    be a concept an earlier lesson taught; those gain no prerequisites of their own."""
    needs = _needs(conn, _with_taught(cmap, taught))
    out: list[Concept] = []
    for c in cmap.concepts:
        parsed = sorted(a for a in needs[c.id] if c.id not in needs[a])  # mutual: leave it to the model
        edges = [PrereqEdge(concept_id=a, origin="parsed") for a in parsed]
        edges += [p for p in c.prerequisites if p.concept_id not in parsed]
        out.append(c.model_copy(update={"prerequisites": edges}))
    return ConceptMap(concepts=out)


def cap_concepts(
    cmap: ConceptMap, limit: int, taught: frozenset[str] = frozenset()
) -> tuple[ConceptMap, list[str]]:
    """At most `limit` concepts (one step each), however many clusters were asked; the best-cited stay."""
    if len(cmap.concepts) <= limit:
        return cmap, []
    ranked = sorted(range(len(cmap.concepts)), key=lambda i: (-len(cmap.concepts[i].citations), i))
    keep = sorted(ranked[:limit])
    ids = {cmap.concepts[i].id for i in keep}
    kept = [
        c.model_copy(update={"prerequisites": [p for p in c.prerequisites if p.concept_id in ids | taught]})
        for c in (cmap.concepts[i] for i in keep)
    ]
    dropped = [c.id for c in cmap.concepts if c.id not in ids]
    return ConceptMap(concepts=kept), [
        f"left out concept(s) over the {limit}-minute limit: {', '.join(dropped)}"
    ]


def concept_requests(
    brief: Brief, units: list[Unit], pipeline: PipelineConfig, taught: Sequence[Concept]
) -> list[str]:
    """One request for each group of units under the budget, each asking for its share of the concepts."""
    total = sum(estimate(u.render()) for u in units)
    out: list[str] = []
    for group in clusters(units, pipeline.concept_budget_tokens):
        share = sum(estimate(u.render()) for u in group) / total
        out.append(_request(brief, group, max(1, math.ceil(brief.minutes * share)), taught))
    return out


def map_concepts(
    caller: Caller,
    conn: sqlite3.Connection,
    brief: Brief,
    pipeline: PipelineConfig,
    units: list[Unit] | None = None,
    taught: Sequence[Concept] = (),
) -> tuple[ConceptMap, list[str]]:
    """The concepts of `units` (the whole change when None) that no earlier lesson `taught`. Their
    prerequisites may name taught ones."""
    units = change_units(conn) if units is None else units
    if not units:
        return ConceptMap(concepts=[]), ["no changed code to explain"]
    maps = [_ask_with_repair(caller, conn, r) for r in concept_requests(brief, units, pipeline, taught)]
    known = frozenset(c.id for c in taught)
    cmap, notes = drop_uncited(conn, without_taught(_as_inferred(merge_maps(maps)), taught), known)
    cmap, capped = cap_concepts(cmap, brief.minutes, known)
    return add_parsed_prereqs(conn, cmap, taught), notes + capped
