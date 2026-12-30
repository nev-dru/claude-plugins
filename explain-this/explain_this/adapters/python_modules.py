"""Tier-1 Python: what each module of the repository binds at its top level, and where an
import leads, read with `ast`. A name that leaves the repository (a builtin, the standard library, an
installed package) is `Outside`."""

import ast
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from enum import Enum

from explain_this.adapters.links import file_key, symbol_key

DEPTH = 8  # re-export and base-class chains followed before giving up
FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


class Outside(Enum):
    """What is known to live outside the repository. Methods called on either kind are not ours; what a
    value's methods return, and what it holds, may be."""

    NAME = "name"  # a module, function or class from outside: everything reached through it is outside
    VALUE = "value"  # a value of an outside type


@dataclass(frozen=True)
class Sym:
    """A definition in this repository. Line 0 means the name is bound in the file some other way than a
    definition the index holds, so the file itself stands for it."""

    path: str
    name: str
    line: int

    @property
    def key(self) -> str:
        return symbol_key(self.path, self.name, self.line) if self.line else file_key(self.path)


@dataclass(frozen=True)
class Mod:
    base: str  # a module or package of this repository: its path without `.py` or `/__init__.py`


@dataclass(frozen=True)
class Inst:
    cls: Sym  # a value whose class is known


Binding = Sym | Mod | Inst | Outside


@dataclass(frozen=True)
class Import:
    module: str | None  # dotted name as written, without the leading dots
    level: int
    name: str | None  # the name taken from the module; None binds the module itself
    whole: bool = False  # `import a.b.c` binds `a` only


@dataclass
class ClassInfo:
    sym: Sym
    bases: list[ast.expr]
    methods: dict[str, FunctionNode] = field(default_factory=dict[str, FunctionNode])
    hints: dict[str, ast.expr] = field(default_factory=dict[str, ast.expr])  # attribute → annotation
    values: dict[str, ast.expr] = field(default_factory=dict[str, ast.expr])  # attribute → class-level value


@dataclass
class Table:
    """What one module binds at its top level."""

    defs: dict[str, Sym] = field(default_factory=dict[str, Sym])
    imports: dict[str, Import] = field(default_factory=dict[str, Import])
    hints: dict[str, ast.expr] = field(default_factory=dict[str, ast.expr])
    values: dict[str, ast.expr] = field(default_factory=dict[str, ast.expr])
    classes: dict[int, ClassInfo] = field(default_factory=dict[int, ClassInfo])
    functions: dict[int, FunctionNode] = field(default_factory=dict[int, FunctionNode])
    stars: list[Import] = field(default_factory=list[Import])


def _top_level(body: Iterable[ast.stmt]) -> Iterator[ast.stmt]:
    """Statements that bind module names, through `if`, `try` and `with` blocks (`if TYPE_CHECKING:`)."""
    for stmt in body:
        yield stmt
        if isinstance(stmt, ast.If | ast.Try | ast.With):
            for name in ("body", "orelse", "finalbody"):
                yield from _top_level(getattr(stmt, name, []))
            for handler in getattr(stmt, "handlers", []):
                yield from _top_level(handler.body)


def import_entries(stmt: ast.Import | ast.ImportFrom) -> Iterator[tuple[str, Import]]:
    for alias in stmt.names:
        if isinstance(stmt, ast.ImportFrom):
            yield alias.asname or alias.name, Import(stmt.module, stmt.level, alias.name)
        elif alias.asname:
            yield alias.asname, Import(alias.name, 0, None)
        else:
            yield alias.name.split(".")[0], Import(alias.name, 0, None, whole=True)


def unsubscripted(base: ast.expr) -> ast.expr:
    """`Base` in `class C(Base[Item])`."""
    return base.value if isinstance(base, ast.Subscript) else base


def _self_attr(target: ast.expr) -> str | None:
    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
        return target.attr
    return None


def _class_info(path: str, node: ast.ClassDef) -> ClassInfo:
    info = ClassInfo(Sym(path, node.name, node.lineno), [unsubscripted(b) for b in node.bases])
    for stmt in node.body:
        if isinstance(stmt, FunctionNode):
            info.methods[stmt.name] = stmt
            _instance_hints(info, stmt)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            info.hints[stmt.target.id] = stmt.annotation
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    info.values[target.id] = stmt.value
    return info


def _self_stores(node: ast.AST, params: dict[str, ast.expr]) -> tuple[list[ast.expr], ast.expr | None]:
    """What an assignment stores into, with the hint it carries or that of the parameter it stores."""
    if isinstance(node, ast.AnnAssign):
        return [node.target], node.annotation
    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name):
        return node.targets, params.get(node.value.id)
    return [], None


def _instance_hints(info: ClassInfo, method: FunctionNode) -> None:
    """`self.x: T = ...` and `self.x = param` (a hinted parameter) say what `self.x` is."""
    params = {a.arg: a.annotation for a in [*method.args.args, *method.args.kwonlyargs] if a.annotation}
    for node in ast.walk(method):
        targets, hint = _self_stores(node, params)
        for target in targets:
            attr = _self_attr(target)
            if attr and hint is not None:
                info.hints.setdefault(attr, hint)


def _table(path: str, tree: ast.Module) -> Table:
    table = Table()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            table.classes[node.lineno] = _class_info(path, node)
        elif isinstance(node, FunctionNode):
            table.functions[node.lineno] = node
    for stmt in _top_level(tree.body):
        _bind(table, path, stmt)
    return table


def _bind(table: Table, path: str, stmt: ast.stmt) -> None:
    if isinstance(stmt, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
        table.defs[stmt.name] = Sym(path, stmt.name, stmt.lineno)
    elif isinstance(stmt, ast.Import | ast.ImportFrom):
        for local, entry in import_entries(stmt):
            if local == "*":
                table.stars.append(entry)
            else:
                table.imports[local] = entry
    elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        table.defs[stmt.target.id] = Sym(path, stmt.target.id, stmt.lineno)
        table.hints[stmt.target.id] = stmt.annotation
    elif isinstance(stmt, ast.Assign):
        for target in stmt.targets:
            if isinstance(target, ast.Name):
                table.defs[target.id] = Sym(path, target.id, stmt.lineno)
                table.values[target.id] = stmt.value


class Project:
    """Every Python file of the repository, parsed once, with module lookups that follow re-exports."""

    def __init__(self, sources: dict[str, str]) -> None:
        self.files = set(sources)
        self.trees: dict[str, ast.Module] = {}
        for path, text in sources.items():
            try:
                self.trees[path] = ast.parse(text, filename=path)
            except (SyntaxError, ValueError, RecursionError):
                continue
        self._tables: dict[str, Table] = {}
        self._top: dict[tuple[str, str], Binding | None] = {}
        self._packages = {p.rsplit("/", 1)[0] for p in self.files if p.endswith("/__init__.py")}
        self._dirs = {"/".join(p.split("/")[:n]) for p in self.files for n in range(1, p.count("/") + 1)}

    def table(self, path: str) -> Table:
        if path not in self._tables:
            tree = self.trees.get(path)
            self._tables[path] = _table(path, tree) if tree else Table()
        return self._tables[path]

    # -- modules -------------------------------------------------------------------------------------
    def module_file(self, base: str) -> str | None:
        for candidate in (f"{base}.py", f"{base}/__init__.py"):
            if candidate in self.files:
                return candidate
        return None

    def _is_module(self, base: str) -> bool:
        return self.module_file(base) is not None or base in self._dirs

    def _roots(self, path: str) -> list[str]:
        """Where an absolute import may start: the repository root, `src/`, then each folder above the file
        that is not itself a package (a script's folder, or a test folder pytest puts on the path)."""
        parts = path.split("/")[:-1]
        above = ["/".join(parts[:n]) for n in range(len(parts), 0, -1)]
        return ["", "src", *(d for d in above if d not in self._packages)]

    def find_module(self, dotted: str, path: str, level: int = 0) -> str | None:
        """The repository module a dotted name means from the file at `path`, or None when it is not ours."""
        tail = dotted.replace(".", "/")
        if level:
            parts = path.split("/")[:-1]
            parts = parts[: len(parts) - (level - 1)] if level > 1 else parts
            base = "/".join([*parts, tail] if tail else parts)
            return base if self._is_module(base) else None
        for root in self._roots(path):
            base = f"{root}/{tail}" if root else tail
            if self._is_module(base):
                return base
        return None

    def member_of_module(self, base: str, name: str, seen: frozenset[tuple[str, str]]) -> Binding | None:
        """What `name` is in the module at `base`: a definition, a re-export, a submodule, else the file."""
        file = self.module_file(base)
        if file is not None and (found := self.lookup(file, name, seen)) is not None:
            return found
        if self._is_module(f"{base}/{name}"):
            return Mod(f"{base}/{name}")
        return Sym(file, name, 0) if file is not None else None

    def import_binding(self, path: str, entry: Import, seen: frozenset[tuple[str, str]]) -> Binding:
        if entry.whole and entry.module:
            first = self.find_module(entry.module.split(".")[0], path)
            return Mod(first) if first is not None else Outside.NAME
        base = self.find_module(entry.module or "", path, entry.level)
        if base is None:
            return Outside.NAME
        if entry.name is None:
            return Mod(base)
        return self.member_of_module(base, entry.name, seen) or Outside.NAME

    def lookup(self, path: str, name: str, seen: frozenset[tuple[str, str]] = frozenset()) -> Binding | None:
        """What a top-level name of the module at `path` is, or None when the module does not bind it."""
        if seen:
            return self._lookup(path, name, seen)
        if (path, name) not in self._top:
            self._top[(path, name)] = self._lookup(path, name, seen)
        return self._top[(path, name)]

    def _lookup(self, path: str, name: str, seen: frozenset[tuple[str, str]]) -> Binding | None:
        if (path, name) in seen or len(seen) > DEPTH:
            return None
        seen = seen | {(path, name)}
        table = self.table(path)
        if name in table.defs:
            return table.defs[name]
        if name in table.imports:
            return self.import_binding(path, table.imports[name], seen)
        for star in table.stars:
            base = self.find_module(star.module or "", path, star.level)
            file = self.module_file(base) if base is not None else None
            if file is not None and (found := self.lookup(file, name, seen)) is not None:
                return found
        return None

    def class_info(self, sym: Sym) -> ClassInfo | None:
        info = self.table(sym.path).classes.get(sym.line)
        return info if info is not None and info.sym == sym else None
