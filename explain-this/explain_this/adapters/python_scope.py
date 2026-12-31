"""Tier-1 Python: what an expression denotes from one place in a file, through enclosing
functions, the module, classes and their bases, and type hints."""

import ast
import builtins
from dataclasses import dataclass, field

from explain_this.adapters.python_modules import (
    DEPTH,
    Binding,
    ClassInfo,
    FunctionNode,
    Inst,
    Mod,
    Outside,
    Project,
    Sym,
)

_BUILTINS = frozenset(dir(builtins))
_PROPERTY = {"property", "cached_property"}
_UNWRAPPED = {"Optional", "Final", "ClassVar", "Annotated", "Required", "NotRequired"}


def decorated(node: FunctionNode, names: set[str]) -> bool:
    found = {d.attr if isinstance(d, ast.Attribute) else getattr(d, "id", "") for d in node.decorator_list}
    return bool(found & names)


@dataclass
class Frame:
    """The names one function binds. A name bound here with no known meaning hides any outer one."""

    names: dict[str, Binding | None] = field(default_factory=dict[str, Binding | None])


class Scope:
    """Name lookup from one place in a file: enclosing functions, then the module, then builtins."""

    def __init__(self, project: Project, path: str, frames: tuple[Frame, ...] = ()) -> None:
        self.project = project
        self.path = path
        self.frames = frames
        self.cls: Sym | None = None  # the class whose method this is, for `super()`

    def bound(self, name: str) -> tuple[bool, Binding | None]:
        """(whether anything binds the name, what it is when that is known)."""
        for frame in reversed(self.frames):
            if name in frame.names:
                return True, frame.names[name]
        found = self.project.lookup(self.path, name)
        if found is not None:
            return True, found
        return (True, Outside.NAME) if name in _BUILTINS else (False, None)

    def module(self, path: str) -> "Scope":
        return Scope(self.project, path)

    # -- what an expression denotes --------------------------------------------------------------------
    def resolve(self, node: ast.expr, depth: int = 0) -> Binding | None:
        if depth > DEPTH:
            return None
        if isinstance(node, ast.Name):
            return self.bound(node.id)[1]
        if isinstance(node, ast.Attribute):
            return self._attribute(node, depth)
        if isinstance(node, ast.Call):
            return self._called(node, depth)
        if isinstance(node, ast.Subscript):
            return Outside.VALUE if self.resolve(node.value, depth + 1) is Outside.NAME else None
        if isinstance(node, ast.Await):
            return self.resolve(node.value, depth + 1)
        return Outside.VALUE if isinstance(node, _LITERALS) else None

    def _attribute(self, node: ast.Attribute, depth: int) -> Binding | None:
        owner = self.resolve(node.value, depth + 1)
        if isinstance(owner, Outside):
            return owner
        if isinstance(owner, Mod):
            return self.project.member_of_module(owner.base, node.attr, frozenset())
        if isinstance(owner, Inst):
            return self.member(owner.cls, node.attr, own=not isinstance(owner, Super))
        if isinstance(owner, Sym):
            return self._of_symbol(owner, node.attr)
        return None

    def _of_symbol(self, sym: Sym, attr: str) -> Binding | None:
        """`sym.attr` where `sym` is a class (a method or class attribute), a property or a module value."""
        if self.project.class_info(sym) is not None:
            return self.member(sym, attr)
        value = self.value_of(sym)
        if isinstance(value, Inst):
            return self.member(value.cls, attr)
        return value if isinstance(value, Outside) else None

    def value_of(self, sym: Sym) -> Binding | None:
        """What a property returns or a module-level name holds, from its type hint or the value given."""
        table, scope = self.project.table(sym.path), self.module(sym.path)
        function = table.functions.get(sym.line)
        if function is not None and function.name == sym.name:
            return scope.hinted(function.returns) if decorated(function, _PROPERTY) else None
        if table.defs.get(sym.name) != sym:
            return None
        if sym.name in table.hints:
            return scope.hinted(table.hints[sym.name])
        return scope.resolve(table.values[sym.name]) if sym.name in table.values else None

    def _called(self, node: ast.Call, depth: int) -> Binding | None:
        """The value a call returns."""
        if isinstance(node.func, ast.Name) and node.func.id == "super" and self.cls is not None:
            return Super(self.cls)
        target = self.resolve(node.func, depth + 1)
        if target is Outside.NAME:
            return Outside.VALUE
        if not isinstance(target, Sym):
            return None
        if self.project.class_info(target) is not None:
            return Inst(target)
        function = self.project.table(target.path).functions.get(target.line)
        if function is None or function.returns is None or function.name != target.name:
            return None
        return self.module(target.path).hinted(function.returns)

    # -- classes ---------------------------------------------------------------------------------------
    def member(self, cls: Sym, attr: str, depth: int = 0, own: bool = True) -> Binding | None:
        """`attr` on the class or one of its bases. A class with an outside base may inherit it from there."""
        info = self.project.class_info(cls)
        if info is None or depth > DEPTH:
            return None
        scope = self.module(cls.path)
        if own and (found := scope._own_member(info, attr)) is not None:
            return found
        outside = False
        for base in info.bases:
            target = scope.resolve(base)
            if isinstance(target, Sym) and (found := self.member(target, attr, depth + 1)) is not None:
                return found
            outside = outside or isinstance(target, Outside)
        return Outside.VALUE if outside else None

    def _own_member(self, info: ClassInfo, attr: str) -> Binding | None:
        if attr in info.methods:
            method = info.methods[attr]
            return Sym(info.sym.path, attr, method.lineno)
        if attr in info.hints:
            return self.hinted(info.hints[attr])
        return self.resolve(info.values[attr]) if attr in info.values else None

    # -- type hints ------------------------------------------------------------------------------------
    def hinted(self, node: ast.expr | None, depth: int = 0) -> Binding | None:
        """The kind of value a type hint promises: an instance of one of our classes, or an outside value."""
        if node is None or depth > DEPTH:
            return None
        if isinstance(node, ast.Constant):
            return self._hint_text(node, depth)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self._hint_union([node.left, node.right], depth)
        if isinstance(node, ast.Subscript):
            return self._hint_generic(node, depth)
        target = self.resolve(node)
        if isinstance(target, Sym):
            return Inst(target) if self.project.class_info(target) is not None else None
        return Outside.VALUE if isinstance(target, Outside) else None

    def _hint_text(self, node: ast.Constant, depth: int) -> Binding | None:
        if node.value is None:
            return Outside.VALUE
        if not isinstance(node.value, str):
            return None
        try:
            return self.hinted(ast.parse(node.value, mode="eval").body, depth + 1)
        except SyntaxError:
            return None

    def _hint_union(self, parts: list[ast.expr], depth: int) -> Binding | None:
        """`X | None` is an X. A union of different things is unknown."""
        real = [p for p in parts if not (isinstance(p, ast.Constant) and p.value is None)]
        kinds = {self.hinted(p, depth + 1) for p in real}
        return kinds.pop() if len(kinds) == 1 else None

    def _hint_generic(self, node: ast.Subscript, depth: int) -> Binding | None:
        name = node.value.attr if isinstance(node.value, ast.Attribute) else getattr(node.value, "id", "")
        if name in _UNWRAPPED:
            inner = node.slice.elts[0] if isinstance(node.slice, ast.Tuple) else node.slice
            return self.hinted(inner, depth + 1)
        if name == "type":
            target = self.resolve(node.slice)
            return target if isinstance(target, Sym) else None
        return self.hinted(node.value, depth + 1)


class Super(Inst):
    """`super()` inside a class: members come from its bases, never from the class itself."""


_LITERALS = (
    ast.Constant,
    ast.JoinedStr,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.Set,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
    ast.Compare,
)
