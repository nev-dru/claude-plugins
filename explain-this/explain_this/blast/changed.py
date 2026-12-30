"""Which definitions a change touches, adds and removes."""

from dataclasses import dataclass

from explain_this.adapters.langs import classify
from explain_this.adapters.tags import Symbol, extract, qualified
from explain_this.blast.files import Sides
from explain_this.blast.index import Catalog, Node, Touched
from explain_this.blast.model import Removed


@dataclass(frozen=True)
class ChangedSymbol:
    node: Node
    added: bool
    own: bool  # changed lines lie in the definition itself, not only in definitions nested in it


def _own(lines: frozenset[int], span: tuple[int, int], inner: list[tuple[int, int]]) -> tuple[bool, bool]:
    """(whether a changed line falls in the span, whether one falls outside every span nested in it)."""
    hit = [n for n in lines if span[0] <= n <= span[1]]
    return bool(hit), any(not any(a <= n <= b for a, b in inner) for n in hit)


def _old_symbols(f: Sides) -> dict[str, Symbol]:
    """The file's definitions before the change, by qualified name."""
    if f.old is None:
        return {}
    lang = classify(f.path, f.old.split("\n", 1)[0])
    if lang.tier == 3 or not lang.language:
        return {}
    return {name: s for s, name in qualified(extract(lang.language, f.old.encode())[0]).items()}


def _old_own(old: dict[str, Symbol], lines: frozenset[int]) -> set[str]:
    """Old definitions that lost lines of their own."""
    spans = {name: (s.start_line, s.end_line) for name, s in old.items()}
    out: set[str] = set()
    for name, span in spans.items():
        inner = [o for o in spans.values() if o != span and span[0] <= o[0] and o[1] <= span[1]]
        if _own(lines, span, inner)[1]:
            out.add(name)
    return out


def _only_moved(f: Sides, node: Node, before: Symbol | None) -> bool:
    """A diff can cover a definition whose text is the same on both sides, when code around it moved."""
    if before is None:
        return False
    old, new = f.lines(new=False), f.lines(new=True)
    return old[before.start_line - 1 : before.end_line] == new[node.ref.line - 1 : node.end]


def _in_file(catalog: Catalog, touched: Touched, f: Sides, old: dict[str, Symbol]) -> list[ChangedSymbol]:
    lost = _old_own(old, touched.old.get(f.path, frozenset()))
    out: list[ChangedSymbol] = []
    for node in catalog.by_path.get(f.path, []):
        inner = [(c.ref.line, c.end) for c in catalog.children(node)]
        hit, own = _own(touched.new.get(f.path, frozenset()), (node.ref.line, node.end), inner)
        if (hit or node.ref.name in lost) and not _only_moved(f, node, old.get(node.ref.name)):
            out.append(ChangedSymbol(node, node.ref.name not in old, own or node.ref.name in lost))
    return out


def changed_symbols(
    catalog: Catalog, files: list[Sides], touched: Touched
) -> tuple[list[ChangedSymbol], list[Removed]]:
    """`files` are both sides of every changed file that may be read."""
    changed: list[ChangedSymbol] = []
    removed: list[Removed] = []
    for f in files:
        old = _old_symbols(f)
        changed += _in_file(catalog, touched, f, old)
        kept = {n.ref.name for n in catalog.by_path.get(f.path, [])}
        removed += [
            Removed(path=f.path, name=name, kind=s.kind, line=s.start_line, still_named=[])
            for name, s in old.items()
            if name not in kept
        ]
    return changed, removed
