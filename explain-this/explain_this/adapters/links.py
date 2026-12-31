"""How a name used in one file is joined to its definition. A use is certain when the file's
own scope or imports say where the name comes from, and possible when only the name matches. Names are
matched inside one language family, and a name match never joins product code to a test."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from explain_this.adapters.langs import LangInfo
from explain_this.adapters.roles import is_test_path
from explain_this.adapters.tags import Ref, Symbol, parents

EdgeKind = Literal["calls", "references", "inherits", "imports"]
Nesting = Literal["any", "member", "top"]
# Languages whose code calls each other directly, so a name in one may be defined in another.
_FAMILIES = {"typescript": "javascript", "tsx": "javascript", "cpp": "c", "kotlin": "java", "scala": "java"}
_CLASS_KINDS = {"class", "interface", "type"}
# A name match is a guess even when one definition has the name, so it never reaches 1.0.
_POSSIBLE_CAP = 0.5


def family(language: str | None) -> str | None:
    return _FAMILIES.get(language, language) if language else None


def is_possible(method: str) -> bool:
    """Whether an edge made with this method is a name match. The method owns the fact; confidence only
    ranks one name match against another."""
    return method.endswith("name_match")


@dataclass
class IndexedFile:
    path: str
    text: str
    lang: LangInfo
    symbols: list[Symbol]
    refs: list[Ref]
    symbol_ids: dict[Symbol, int]
    file_id: int


@dataclass(frozen=True)
class Use:
    """One place a file uses a name. `targets` are the node keys in scope for it. With none, nothing in
    the file says where the name comes from and every definition of that name in the family is a
    candidate; `nesting` then says which definitions can be meant at all."""

    line: int
    edge: EdgeKind
    name: str
    targets: tuple[str, ...] = ()
    certain: bool = True  # False when several definitions in scope share the name
    nesting: Nesting = "any"
    via: Literal["ast", "ts"] = "ts"
    end: int = 0  # last line of the use (a call with its arguments); 0 when it is `line`


@dataclass(frozen=True)
class Definition:
    key: str
    node_id: int
    path: str
    name: str
    kind: str
    in_class: bool
    top: bool


@dataclass(frozen=True)
class Link:
    """One use joined to its targets: the edge to write from the enclosing symbol and from any changed
    lines that hold it."""

    line: int
    edge: EdgeKind
    targets: tuple[int, ...]
    method: str
    confidence: float
    end: int = 0

    @property
    def span(self) -> tuple[int, int]:
        return self.line, max(self.line, self.end)


def file_key(path: str) -> str:
    return f"file:{path}"


def symbol_key(path: str, name: str, line: int) -> str:
    return f"{path}::{name}@L{line}"


def _definitions(f: IndexedFile) -> Iterable[Definition]:
    around = parents(f.symbols)
    for s, node_id in f.symbol_ids.items():
        parent = around[s]
        in_class = parent is not None and parent.kind in _CLASS_KINDS
        key = symbol_key(f.path, s.name, s.start_line)
        yield Definition(key, node_id, f.path, s.name, s.kind, in_class, parent is None)


@dataclass
class SymbolIndex:
    """Every indexed definition, by file and by language family."""

    files: dict[str, IndexedFile]
    ids: dict[str, int] = field(default_factory=dict[str, int])
    _in_file: dict[tuple[str, str], list[Definition]] = field(
        default_factory=lambda: defaultdict[tuple[str, str], list[Definition]](list)
    )
    _in_family: dict[tuple[str, str], list[Definition]] = field(
        default_factory=lambda: defaultdict[tuple[str, str], list[Definition]](list)
    )

    def __post_init__(self) -> None:
        for f in self.files.values():
            self.ids[file_key(f.path)] = f.file_id
            fam = family(f.lang.language)
            for d in _definitions(f):
                self.ids[d.key] = d.node_id
                self._in_file[(f.path, d.name)].append(d)
                if fam:
                    self._in_family[(fam, d.name)].append(d)

    def named(self, paths: Iterable[str], name: str) -> list[Definition]:
        return [d for p in paths for d in self._in_file.get((p, name), [])]

    def candidates(self, f: IndexedFile, use: Use) -> list[Definition]:
        """Definitions a name-only use may mean: same family, and never a test's when `f` is product."""
        fam = family(f.lang.language)
        found = self._in_family.get((fam, use.name), []) if fam else []
        product = not is_test_path(f.path)
        return [d for d in found if _fits(d, use.nesting) and not (product and is_test_path(d.path))]

    def node_ids(self, use: Use) -> tuple[int, ...]:
        """Ids for the keys in scope for a use. Only an import points at a file. A name its file binds some
        other way than a definition (a loop, an unpacking, a default export) has no node, and the import
        of that file already joins the two."""
        imports = use.edge == "imports"
        out: list[int] = []
        for key in use.targets:
            path = key.split("::", 1)[0]
            node_id = self.ids.get(key) if imports or path != key else None
            if node_id is None and imports:
                node_id = self.ids.get(file_key(path))
            if node_id is not None and node_id not in out:
                out.append(node_id)
        return tuple(out)


def _fits(d: Definition, nesting: Nesting) -> bool:
    if nesting == "member":
        return d.in_class
    return d.top if nesting == "top" else True


def link(index: SymbolIndex, f: IndexedFile, use: Use) -> Link | None:
    """The edge for one use, or None when it joins no node: the name is defined nowhere it could mean, or
    it is in scope without a definition of its own."""
    if use.targets:
        ids = index.node_ids(use)
        certain = use.certain
    else:
        ids = tuple(d.node_id for d in index.candidates(f, use))
        certain = False
    if not ids:
        return None
    if certain:
        return Link(use.line, use.edge, ids, f"{use.via}_resolved", 1.0, use.end)
    return Link(use.line, use.edge, ids, f"{use.via}_name_match", min(_POSSIBLE_CAP, 1.0 / len(ids)), use.end)
