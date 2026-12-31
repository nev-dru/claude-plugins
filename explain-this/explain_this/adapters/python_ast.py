"""Tier-1 Python: every use of a name in a file, with where it comes from. A name that leaves
the repository gives no use at all. A name nothing explains is left to be matched by name, which is only
ever possible."""

import ast
from collections.abc import Iterable, Iterator

from explain_this.adapters.links import EdgeKind, Nesting, Use
from explain_this.adapters.python_modules import (
    Binding,
    FunctionNode,
    Inst,
    Mod,
    Project,
    Sym,
    import_entries,
    unsubscripted,
)
from explain_this.adapters.python_scope import Frame, Scope, decorated

__all__ = ["Project", "uses"]


def _stored_names(node: ast.AST) -> Iterator[ast.AST]:
    """Nodes of one function's own body: nested functions, classes and lambdas keep their names."""
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
            yield from _stored_names(child)


def _params(args: ast.arguments) -> list[ast.arg]:
    extra = [a for a in (args.vararg, args.kwarg) if a is not None]
    return [*args.posonlyargs, *args.args, *args.kwonlyargs, *extra]


class _Walker(ast.NodeVisitor):
    """Walks one file and records every use of a name that is, or may be, defined in the repository."""

    def __init__(self, project: Project, path: str) -> None:
        self.project = project
        self.path = path
        self.scope = Scope(project, path)
        self.classes: list[Sym] = []
        self.uses: list[Use] = []

    # -- recording -------------------------------------------------------------------------------------
    def _use(self, node: ast.AST, edge: EdgeKind, target: Sym, end: int = 0) -> None:
        self.uses.append(
            Use(getattr(node, "lineno", 0), edge, target.name, (target.key,), via="ast", end=end)
        )

    def _guess(self, node: ast.AST, edge: EdgeKind, name: str, nesting: Nesting, end: int = 0) -> None:
        self.uses.append(Use(getattr(node, "lineno", 0), edge, name, nesting=nesting, via="ast", end=end))

    # -- scopes ----------------------------------------------------------------------------------------
    def _frame(self, node: FunctionNode | ast.Lambda, owner: Sym | None) -> Frame:
        frame = Frame()
        params = _params(node.args)
        for a in params:
            frame.names[a.arg] = self.scope.hinted(a.annotation)
        if owner is not None and params and not isinstance(node, ast.Lambda):
            self._bind_self(frame, node, params[0].arg, owner)
        if not isinstance(node, ast.Lambda):
            self._bind_locals(frame, node)
        return frame

    @staticmethod
    def _bind_self(frame: Frame, node: FunctionNode, first: str, owner: Sym) -> None:
        if decorated(node, {"staticmethod"}):
            return
        frame.names[first] = owner if decorated(node, {"classmethod"}) else Inst(owner)

    def _bind_locals(self, frame: Frame, node: FunctionNode) -> None:
        """Every name the function assigns is local. Its meaning is known only when every binding of it
        agrees, so a later rebinding never leaves a stale certainty."""
        inner = Scope(self.project, self.path, (*self.scope.frames, frame))
        inner.cls = self.scope.cls
        free: set[str] = set()
        seen: dict[str, set[Binding | None]] = {name: {meaning} for name, meaning in frame.names.items()}
        covered: set[int] = set()  # targets already given a meaning by their assignment
        for child in _stored_names(node):
            if isinstance(child, ast.Global | ast.Nonlocal):
                free.update(child.names)
            for name, meaning in self._bindings(child, inner, covered):
                seen.setdefault(name, set()).add(meaning)
        for name, meanings in seen.items():
            if name not in free:
                frame.names[name] = next(iter(meanings)) if len(meanings) == 1 else None

    @staticmethod
    def _typed_target(node: ast.AST, scope: Scope) -> tuple[ast.Name, Binding | None] | None:
        """An assignment to one plain name, with what its hint or its value says the name holds."""
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            return node.target, scope.hinted(node.annotation)
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            return node.targets[0], scope.resolve(node.value)
        return None

    def _bindings(
        self, node: ast.AST, scope: Scope, covered: set[int]
    ) -> Iterator[tuple[str, Binding | None]]:
        if typed := self._typed_target(node, scope):
            covered.add(id(typed[0]))
            yield typed[0].id, typed[1]
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            yield node.name, Sym(self.path, node.name, node.lineno)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            for local, entry in import_entries(node):
                yield local, self.project.import_binding(self.path, entry, frozenset())
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and id(node) not in covered:
            yield node.id, None
        elif isinstance(node, ast.ExceptHandler) and node.name:
            yield node.name, None

    def _enter(self, node: FunctionNode | ast.Lambda, body: Iterable[ast.AST]) -> None:
        owner = self.classes[-1] if self.classes and self._is_method(node) else None
        frame = self._frame(node, owner)
        outer, classes = self.scope, self.classes
        self.scope = Scope(self.project, self.path, (*outer.frames, frame))
        self.scope.cls = owner or outer.cls
        self.classes = []
        for child in body:
            self.visit(child)
        self.scope, self.classes = outer, classes

    def _is_method(self, node: ast.AST) -> bool:
        info = self.project.class_info(self.classes[-1])
        return info is not None and any(m is node for m in info.methods.values())

    # -- definitions -----------------------------------------------------------------------------------
    def _visit_function(self, node: FunctionNode) -> None:
        for outer in [*node.decorator_list, *node.args.defaults, *node.args.kw_defaults]:
            if outer is not None:
                self.visit(outer)
        for hint in [*(a.annotation for a in _params(node.args)), node.returns]:
            self._visit_hint(hint)
        self._enter(node, node.body)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self._enter(node, [node.body])

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for outer in [*node.decorator_list, *(k.value for k in node.keywords)]:
            self.visit(outer)
        for base in node.bases:
            self._inherit(base)
        self.classes.append(Sym(self.path, node.name, node.lineno))
        for stmt in node.body:
            self.visit(stmt)
        self.classes.pop()

    def _inherit(self, written: ast.expr) -> None:
        base = unsubscripted(written)
        target = self.scope.resolve(base)
        name = base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", None)
        if isinstance(target, Sym):
            self._use(base, "inherits", target)
        elif target is None and name:
            self._guess(base, "inherits", name, "top")
        if isinstance(written, ast.Subscript):  # the Item in Base[Item]
            self.visit(written.slice)

    def _visit_hint(self, hint: ast.expr | None) -> None:
        if isinstance(hint, ast.Constant) and isinstance(hint.value, str):
            try:
                parsed = ast.parse(hint.value, mode="eval").body
            except SyntaxError:
                return
            for part in ast.walk(parsed):
                ast.copy_location(part, hint)
            self.visit(parsed)
        elif hint is not None:
            self.visit(hint)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._visit_hint(node.annotation)
        self.visit(node.target)
        if node.value is not None:
            self.visit(node.value)

    # -- imports ---------------------------------------------------------------------------------------
    def _visit_import(self, node: ast.Import | ast.ImportFrom) -> None:
        for _local, entry in import_entries(node):
            target = self.project.import_binding(self.path, entry, frozenset())
            base = self.project.find_module(entry.module or "", self.path, entry.level)
            file = self.project.module_file(base) if base is not None else None
            if file is not None:
                self._use(node, "imports", Sym(file, entry.module or "", 0))
            if isinstance(target, Sym):
                self._use(node, "imports", target)
            elif isinstance(target, Mod) and (module := self.project.module_file(target.base)) is not None:
                self._use(node, "imports", Sym(module, target.base, 0))

    def visit_Import(self, node: ast.Import) -> None:
        self._visit_import(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self._visit_import(node)

    # -- uses ------------------------------------------------------------------------------------------
    def visit_Call(self, node: ast.Call) -> None:
        target = self.scope.resolve(node.func)
        end = node.end_lineno or 0
        if isinstance(target, Inst):  # calling a value runs its class's `__call__`
            target = self.scope.member(target.cls, "__call__")
        if isinstance(target, Sym):
            self._use(node.func, "calls", target, end)
        elif target is None:
            self._unknown_call(node.func, end)
        if isinstance(node.func, ast.Attribute):
            self.visit(node.func.value)
        elif not isinstance(node.func, ast.Name):
            self.visit(node.func)
        for part in [*node.args, *(k.value for k in node.keywords)]:
            self.visit(part)

    def _unknown_call(self, func: ast.expr, end: int) -> None:
        """A call nothing explains. A method on a value of unknown type may be any method of that name; a
        bare name nothing binds may be any top-level definition; a local variable is called dynamically."""
        if isinstance(func, ast.Attribute):
            self._guess(func, "calls", func.attr, "member", end)
        elif isinstance(func, ast.Name) and not self.scope.bound(func.id)[0]:
            self._guess(func, "calls", func.id, "top", end)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            target = self.scope.bound(node.id)[1]
            if isinstance(target, Sym):
                self._use(node, "references", target)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        target = self.scope.resolve(node) if isinstance(node.ctx, ast.Load) else None
        if isinstance(target, Sym):
            self._use(node, "references", target)
        self.visit(node.value)


def uses(project: Project, path: str) -> list[Use] | None:
    """Every use in one file, or None when the file does not parse (its tags then stand in)."""
    tree = project.trees.get(path)
    if tree is None:
        return None
    walker = _Walker(project, path)
    walker.visit(tree)
    return walker.uses
