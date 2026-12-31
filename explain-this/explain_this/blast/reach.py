"""Who uses what changed, read from the index's links: outside users, callers of changed signatures, and
whether a test reaches each changed definition."""

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass

from explain_this.adapters.langs import language_of
from explain_this.adapters.links import family, is_possible
from explain_this.adapters.roles import file_role, is_test_path
from explain_this.blast.changed import ChangedSymbol
from explain_this.blast.index import Catalog, Node, View
from explain_this.blast.model import (
    Caller,
    CallerState,
    ChangeKind,
    Edge,
    FileUse,
    OutsideFile,
    OutsideFiles,
    Reach,
    Removed,
    Signature,
    TestReach,
    Untested,
    Use,
)

_USES = ("calls", "references", "inherits", "imports")
# What a test reaches when it constructs a class.
_CONSTRUCTORS = {"__init__", "__new__", "__post_init__", "constructor"}
_RUNS = {"function", "method", "class", "constant"}  # kinds a test can reach; types and interfaces do not run
# Python reads these itself and nothing names them, so no link could show a test reaching them.
_READ_BY_PYTHON = {"__all__"}


@dataclass(frozen=True)
class _Incoming:
    """One edge into a changed definition, from code that is not a changed-line unit."""

    src: int | None  # the using definition; None when the use is at the top of its file
    path: str
    edge: Edge
    possible: bool
    confidence: float
    spans: list[tuple[int, int]]


def _incoming(view: View, dst: int, kinds: tuple[str, ...]) -> list[_Incoming]:
    rows = view.conn.execute(
        "SELECT e.src, e.kind, e.method, e.confidence, e.lines, s.kind AS src_kind, s.path FROM edges e "
        f"JOIN nodes s ON s.id = e.src WHERE e.dst = ? AND e.kind IN ({','.join('?' * len(kinds))}) "
        "AND s.kind != 'hunk' AND e.status IN ('auto', 'accepted') ORDER BY s.path, s.start_line, e.kind",
        (dst, *kinds),
    ).fetchall()
    out: list[_Incoming] = []
    for r in rows:
        src = int(r["src"]) if r["src_kind"] != "file" else None
        if src is not None and (src == dst or view.catalog.nested_in(src, dst)):
            continue  # a definition using itself is not outside it
        spans = [(int(a), int(b)) for a, b in json.loads(r["lines"] or "[]")]
        out.append(
            _Incoming(src, str(r["path"]), r["kind"], is_possible(r["method"]), float(r["confidence"]), spans)
        )
    return out


def _name(catalog: Catalog, src: int | None) -> str | None:
    node = catalog.nodes.get(src) if src is not None else None
    return node.ref.name if node is not None else None


def _is_test(path: str) -> bool:
    return is_test_path(path) or file_role(path) in ("test", "test data")


# -- outside users ------------------------------------------------------------------------------------
def _use(view: View, found: _Incoming) -> Use | None:
    """The use as seen from outside the change, or None when every line of it is part of the change."""
    lines = [a for a, b in found.spans if not view.touched.changed(found.path, a, b)]
    if found.spans and not lines:
        return None
    return Use(
        path=found.path,
        role=file_role(found.path),
        test=_is_test(found.path),
        symbol=_name(view.catalog, found.src),
        edge=found.edge,
        lines=lines,
        file_changed=found.path in view.touched.paths,
        confidence=round(found.confidence, 2),
    )


def reach_of(view: View, changed: ChangedSymbol, tests: TestReach | None) -> Reach:
    """Whoever uses a class uses its methods, and whoever calls a function runs what is nested in it: a
    definition changed only inside counts as changed for its users."""
    certain: list[Use] = []
    possible: list[Use] = []
    for found in _incoming(view, changed.node.id, _USES):
        use = _use(view, found)
        if use is not None:
            (possible if found.possible else certain).append(use)
    possible.sort(key=lambda u: (-u.confidence, u.path, u.lines))
    change: ChangeKind = "added" if changed.added else "changed" if changed.own else "changed inside"
    return Reach(symbol=changed.node.ref, change=change, tests=tests, certain=certain, possible=possible)


def outside_files(reaches: list[Reach], possible: bool) -> OutsideFiles:
    """Unchanged files by what they use of the change."""
    uses: dict[str, list[FileUse]] = defaultdict(list)
    for reach in reaches:
        for use in reach.possible if possible else reach.certain:
            if not use.file_changed:
                uses[use.path].append(FileUse(target=reach.symbol, edge=use.edge, lines=use.lines))
    files = [OutsideFile(path=p, role=file_role(p), uses=uses[p]) for p in sorted(uses)]
    return OutsideFiles(
        product=[f for f in files if not _is_test(f.path)], tests=[f for f in files if _is_test(f.path)]
    )


# -- changed signatures -------------------------------------------------------------------------------
def _caller(view: View, found: _Incoming) -> Caller:
    changed = [a for a, b in found.spans if view.touched.changed(found.path, a, b)]
    unchanged = [a for a, b in found.spans if not view.touched.changed(found.path, a, b)]
    state: CallerState = "not updated"
    if changed:
        state = "partly updated" if unchanged else "updated"
    return Caller(
        path=found.path,
        symbol=_name(view.catalog, found.src),
        test=_is_test(found.path),
        state=state,
        changed_lines=changed,
        unchanged_lines=unchanged,
    )


def signatures(view: View, changed: list[ChangedSymbol]) -> list[Signature]:
    """A caller counts as updated when the lines of its call, arguments included, are part of the change."""
    out: list[Signature] = []
    for c in changed:
        if not c.node.attrs.get("signature_changed"):
            continue
        found = _incoming(view, c.node.id, ("calls",))
        out.append(
            Signature(
                symbol=c.node.ref,
                before=str(c.node.attrs.get("old_signature", "")),
                after=c.node.signature,
                certain=[_caller(view, f) for f in found if not f.possible],
                possible=[_caller(view, f) for f in found if f.possible],
            )
        )
    return out


# -- tests --------------------------------------------------------------------------------------------
def _constructors(catalog: Catalog) -> dict[int, list[int]]:
    out: dict[int, list[int]] = defaultdict(list)
    for node in catalog.nodes.values():
        if node.parent is not None and node.ref.name.rsplit(".", 1)[-1] in _CONSTRUCTORS:
            out[node.parent].append(node.id)
    return out


def _spread(start: set[int], edges: dict[int, list[int]]) -> set[int]:
    seen = set(start)
    queue = list(start)
    while queue:
        for nxt in edges.get(queue.pop(), []):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return seen


def test_reach(conn: sqlite3.Connection, catalog: Catalog) -> tuple[set[int], set[int]]:
    """Definitions a test reaches by following calls, references and base classes out of the test files:
    (through certain links only, through possible links too)."""
    certain: dict[int, list[int]] = defaultdict(list)
    every: dict[int, list[int]] = defaultdict(list)
    for cls, members in _constructors(catalog).items():
        certain[cls] += members
        every[cls] += members
    rows = conn.execute(
        "SELECT e.src, e.dst, e.method FROM edges e JOIN nodes s ON s.id = e.src "
        "WHERE e.kind IN ('calls', 'references', 'inherits') AND s.kind != 'hunk' "
        "AND e.status IN ('auto', 'accepted')"
    )
    for src, dst, method in rows:
        every[int(src)].append(int(dst))
        if not is_possible(method):
            certain[int(src)].append(int(dst))
    start = {
        int(r[0])
        for r in conn.execute("SELECT id, path FROM nodes WHERE kind != 'hunk' AND path IS NOT NULL")
        if is_test_path(str(r[1]))
    }
    return _spread(start, certain), _spread(start, every)


def tested(node: Node, own: bool, reach: tuple[set[int], set[int]]) -> TestReach | None:
    """None when the question does not apply: test code, code that does not run, a class changed only
    inside its methods (each method answers for itself), or a file that is not code."""
    path = node.ref.path
    asked = own and node.ref.kind in _RUNS and node.ref.name not in _READ_BY_PYTHON
    if not asked or _is_test(path) or file_role(path) != "code":
        return None
    if node.id in reach[0]:
        return "reached"
    return "possibly reached" if node.id in reach[1] else "not reached"


def untested(reaches: list[Reach]) -> Untested:
    return Untested(
        reached=sum(1 for r in reaches if r.tests == "reached"),
        possibly_reached=[r.symbol for r in reaches if r.tests == "possibly reached"],
        not_reached=[r.symbol for r in reaches if r.tests == "not reached"],
    )


# -- removed definitions ------------------------------------------------------------------------------
def still_named(conn: sqlite3.Connection, removed: list[Removed]) -> list[Removed]:
    """Names the links could not join to anything, that a removed definition of the same language family
    had. Only the name says they are the same."""
    out: list[Removed] = []
    for gone in removed:
        fam = family(language_of(gone.path))
        rows = conn.execute(
            "SELECT DISTINCT n.path, u.line FROM unresolved_refs u JOIN nodes n ON n.id = u.src_node "
            "WHERE u.name = ? ORDER BY n.path, u.line",
            (gone.name.rsplit(".", 1)[-1],),
        )
        sites = [f"{p}:{line}" for p, line in rows if family(language_of(str(p))) == fam]
        out.append(gone.model_copy(update={"still_named": sites}))
    return out
