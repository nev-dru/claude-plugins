"""Symbols and references from tree-sitter tags queries (works for every tier-1/2 language)."""

from dataclasses import dataclass
from functools import cache
from typing import Literal

import tree_sitter as ts
import tree_sitter_language_pack as tslp

from explain_this.adapters import grammars

RefKind = Literal["call", "type", "class", "inherits"]
_DEF_KINDS = {"function", "method", "class", "type", "interface", "module", "constant"}
_REF_KINDS: dict[str, RefKind] = {
    "call": "call",
    "type": "type",
    "class": "class",
    "implementation": "inherits",
}
# The field a grammar gives the expression a member is read from: `a.b` in `a.b.c()`, `pkg` in `pkg.Type`.
_RECEIVER_FIELDS = (
    "object",
    "operand",
    "value",
    "receiver",
    "package",
    "scope",
    "path",
    "argument",
    "expression",
)
# Upstream tree-sitter-typescript ships only TS-specific tags and expects JavaScript's to be prepended.
_BASE_QUERIES = {"typescript": ["javascript"], "tsx": ["javascript"]}
# The bundled Python query looks for module constants under an `expression_statement`, which this grammar
# does not produce, so it finds none.
_EXTRA_QUERIES = {"python": "(module (assignment left: (identifier) @name) @definition.constant)"}


@dataclass(frozen=True)
class Symbol:
    name: str
    kind: str
    start_line: int
    end_line: int
    text: str
    signature: str


@dataclass(frozen=True)
class Ref:
    name: str
    kind: RefKind
    line: int
    receiver: str | None = None  # what the name is read from (`a.b` in `a.b.c()`); None for a bare name
    end_line: int = 0  # last line of the whole reference (a call with its arguments); 0 when it is `line`


@cache
def _query(language: str) -> ts.Query:
    own = tslp.get_tags_query(language)
    if not own:
        raise ValueError(f"no tags query for {language}")
    parts = [tslp.get_tags_query(base) or "" for base in _BASE_QUERIES.get(language, [])]
    extra = _EXTRA_QUERIES.get(language, "")
    return ts.Query(grammars.language_for(language), "\n".join([*parts, own, extra]))


def _text(node: ts.Node) -> str:
    return (node.text or b"").decode("utf-8", errors="replace")


def _receiver(name: ts.Node) -> str | None:
    parent = name.parent
    if parent is None:
        return None
    for field in _RECEIVER_FIELDS:
        owner = parent.child_by_field_name(field)
        if owner is not None and owner.id != name.id:
            return _text(owner)
    return None


def _signature(node: ts.Node, text: str) -> str:
    """Everything before the body, whitespace-collapsed, so wrapped parameter lists are compared whole."""
    body = node.child_by_field_name("body")
    head = text[: body.start_byte - node.start_byte] if body is not None else text.split("\n", 1)[0]
    return " ".join(head.split()).removesuffix(" {").removesuffix(":").strip()


def parents(symbols: list[Symbol]) -> dict[Symbol, Symbol | None]:
    """The smallest symbol each symbol is nested in (a method's class), or None at the top of the file."""
    out: dict[Symbol, Symbol | None] = {}
    for s in symbols:
        around = [
            p
            for p in symbols
            if p is not s
            and p.start_line <= s.start_line
            and p.end_line >= s.end_line
            and (p.start_line, p.end_line) != (s.start_line, s.end_line)
        ]
        out[s] = min(around, key=lambda p: p.end_line - p.start_line, default=None)
    return out


def qualified(symbols: list[Symbol]) -> dict[Symbol, str]:
    """`Outer.name` for symbols nested in another symbol (methods), so same-named methods don't collide."""
    return {s: f"{p.name}.{s.name}" if p else s.name for s, p in parents(symbols).items()}


def extract(language: str, source: bytes) -> tuple[list[Symbol], list[Ref]]:
    tree = grammars.parser_for(language).parse(source)
    symbols: list[Symbol] = []
    refs: list[Ref] = []
    # Keep the cursor referenced while its captures are read. (The segfaults first blamed on this were
    # heap corruption in py-tree-sitter 0.26.0, now pinned out; holding the cursor is still the safe form.)
    cursor = ts.QueryCursor(_query(language))
    for _, caps in cursor.matches(tree.root_node):
        names = caps.get("name")
        if not names:
            continue
        name = _text(names[0])
        for capture, nodes in caps.items():
            role, _, kind = capture.partition(".")
            if role == "definition" and kind in _DEF_KINDS:
                node = nodes[0]
                text = _text(node)
                signature = _signature(node, text) or name
                symbols.append(
                    Symbol(name, kind, node.start_point.row + 1, node.end_point.row + 1, text, signature)
                )
            elif role == "reference" and kind in _REF_KINDS:
                node = nodes[0]
                start, end = node.start_point.row + 1, node.end_point.row + 1
                refs.append(Ref(name, _REF_KINDS[kind], start, _receiver(names[0]), end))
    return symbols, refs
