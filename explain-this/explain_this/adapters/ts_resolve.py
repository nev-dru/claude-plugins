"""Tier-2 languages: where each tagged reference comes from. JavaScript and TypeScript follow
relative imports and `require`; Go follows its package folder and module imports; every other language
knows only its own file. Whatever these do not explain is left to be matched by name."""

import posixpath
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

import tree_sitter as ts

from explain_this.adapters import grammars
from explain_this.adapters.links import EdgeKind, IndexedFile, SymbolIndex, Use, family, file_key
from explain_this.adapters.roles import is_test_path
from explain_this.adapters.tags import Ref

_JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".d.ts")
_GO_MODULE = re.compile(r"^module\s+(\S+)", re.MULTILINE)
_EDGES: dict[str, EdgeKind] = {"call": "calls", "inherits": "inherits"}
# Objects every JavaScript runtime or page provides. `window.Thing.method()` is not one: `Thing` may be ours.
_JS_GLOBALS = frozenset(
    [
        "Array",
        "ArrayBuffer",
        "BigInt",
        "Boolean",
        "Date",
        "Error",
        "Intl",
        "JSON",
        "Map",
        "Math",
        "Number",
        "Object",
        "Promise",
        "Proxy",
        "Reflect",
        "RegExp",
        "Set",
        "String",
        "Symbol",
        "URL",
        "WeakMap",
        "WeakSet",
        "console",
        "crypto",
        "document",
        "globalThis",
        "history",
        "localStorage",
        "location",
        "navigator",
        "performance",
        "process",
        "sessionStorage",
        "window",
    ]
)
_JS_BUILTINS = frozenset(
    [
        "require",
        "parseInt",
        "parseFloat",
        "isNaN",
        "isFinite",
        "setTimeout",
        "clearTimeout",
        "setInterval",
        "clearInterval",
        "fetch",
        "encodeURIComponent",
        "decodeURIComponent",
        "structuredClone",
        "queueMicrotask",
        "requestAnimationFrame",
    ]
)
_GO_BUILTINS = frozenset(
    [
        "append",
        "cap",
        "clear",
        "close",
        "complex",
        "copy",
        "delete",
        "imag",
        "len",
        "make",
        "max",
        "min",
        "new",
        "panic",
        "print",
        "println",
        "real",
        "recover",
        "bool",
        "byte",
        "error",
        "float32",
        "float64",
        "int",
        "int8",
        "int16",
        "int32",
        "int64",
        "rune",
        "string",
        "uint",
        "uint8",
        "uint16",
        "uint32",
        "uint64",
        "uintptr",
        "any",
    ]
)


@dataclass(frozen=True)
class _Bound:
    """What an imported local name stands for."""

    files: tuple[str, ...] | None  # the repository files it comes from; None when it comes from outside
    name: str | None  # its name there; None when it stands for the whole module or package


@dataclass(frozen=True)
class _Rules:
    self_names: frozenset[str] = frozenset({"this", "self", "super"})
    builtins: frozenset[str] = frozenset()
    globals: frozenset[str] = frozenset()
    package_scope: bool = False  # every file of the folder shares one scope (Go)


_RULES = {
    "javascript": _Rules(frozenset({"this"}), _JS_BUILTINS, _JS_GLOBALS),
    "go": _Rules(frozenset(), _GO_BUILTINS, frozenset(), package_scope=True),
}


@dataclass
class _Scan:
    """What a second pass over a file's syntax tree finds that the tags query does not capture."""

    bound: dict[str, _Bound] = field(default_factory=dict[str, _Bound])
    imported: list[tuple[int, str]] = field(default_factory=list[tuple[int, str]])  # (line, file)
    named: list[tuple[int, str, str]] = field(
        default_factory=list[tuple[int, str, str]]
    )  # (line, file, name)
    refs: list[Ref] = field(default_factory=list[Ref])


def _text(node: ts.Node | None) -> str:
    return (node.text or b"").decode("utf-8", errors="replace") if node is not None else ""


def _string(node: ts.Node | None) -> str:
    return _text(node).strip("\"'`")


def _walk(node: ts.Node) -> Iterator[ts.Node]:
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.children))


class Resolver:
    """Shared across one repository's files: which files exist and where Go modules start."""

    def __init__(self, index: SymbolIndex) -> None:
        self.index = index
        self.paths = set(index.files)
        self._go_modules = {
            m[1]: posixpath.dirname(f.path)
            for f in index.files.values()
            if posixpath.basename(f.path) == "go.mod" and (m := _GO_MODULE.search(f.text))
        }
        self._go_folders: dict[str, list[str]] = {}
        for f in index.files.values():
            if f.lang.language == "go":
                self._go_folders.setdefault(posixpath.dirname(f.path), []).append(f.path)

    # -- where a module specifier leads ----------------------------------------------------------------
    def _js_file(self, importer: str, spec: str) -> str | None:
        if not spec.startswith("."):
            return None
        base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), spec))
        stems = [base, *(f"{base}{s}" for s in _JS_SUFFIXES), *(f"{base}/index{s}" for s in _JS_SUFFIXES)]
        if base.endswith(".js"):  # TypeScript sources import their own files by the compiled name
            stems += [f"{base[:-3]}.ts", f"{base[:-3]}.tsx"]
        return next((p for p in stems if p in self.paths), None)

    def _go_package(self, importer: str, spec: str) -> tuple[str, ...] | None:
        """The files of the package an import path names, without tests unless a test imports it."""
        for module, root in self._go_modules.items():
            if spec == module or spec.startswith(module + "/"):
                folder = posixpath.normpath(posixpath.join(root, spec[len(module) :].lstrip("/")))
                return self._go_files("" if folder == "." else folder, importer)
        return None

    def _go_files(self, folder: str, importer: str) -> tuple[str, ...]:
        files = self._go_folders.get(folder, [])
        return tuple(p for p in files if is_test_path(importer) or not is_test_path(p))

    # -- the second pass -------------------------------------------------------------------------------
    def _scan(self, f: IndexedFile) -> _Scan:
        scan = _Scan()
        fam = family(f.lang.language)
        if fam not in _RULES or f.lang.language is None:
            return scan
        tree = grammars.parser_for(f.lang.language).parse(f.text.encode())
        visit = self._js_node if fam == "javascript" else self._go_node
        for node in _walk(tree.root_node):
            visit(f, node, scan)
        return scan

    def _bind_js(self, f: IndexedFile, scan: _Scan, spec: str, line: int) -> tuple[str, ...] | None:
        target = self._js_file(f.path, spec)
        if target is not None:
            scan.imported.append((line, target))
        return (target,) if target is not None else None

    def _js_import(self, f: IndexedFile, node: ts.Node, scan: _Scan, line: int) -> None:
        source = node.child_by_field_name("source")
        if source is None:
            return
        files = self._bind_js(f, scan, _string(source), line)
        for local, name in _js_import_names(node):
            scan.bound[local] = _Bound(files, name)
            if files and name:
                scan.named.append((line, files[0], name))

    def _js_node(self, f: IndexedFile, node: ts.Node, scan: _Scan) -> None:
        line = node.start_point.row + 1
        if node.type in ("import_statement", "export_statement"):
            self._js_import(f, node, scan, line)
        elif node.type == "call_expression" and _text(node.child_by_field_name("function")) == "require":
            self._js_require(f, node, scan, line)
        elif node.type in ("class_heritage", "extends_clause", "implements_clause"):
            for child in node.children:
                if child.type in ("identifier", "type_identifier"):
                    scan.refs.append(Ref(_text(child), "inherits", line))

    def _js_require(self, f: IndexedFile, node: ts.Node, scan: _Scan, line: int) -> None:
        args = node.child_by_field_name("arguments")
        first = args.named_children[0] if args is not None and args.named_children else None
        if first is None or first.type != "string":
            return
        files = self._bind_js(f, scan, _string(first), line)
        declarator = node.parent
        if declarator is None or declarator.type != "variable_declarator":
            return
        for local, name in _js_pattern_names(declarator.child_by_field_name("name")):
            scan.bound[local] = _Bound(files, name)
            if files and name:
                scan.named.append((line, files[0], name))

    def _go_node(self, f: IndexedFile, node: ts.Node, scan: _Scan) -> None:
        if node.type != "import_spec":
            return
        spec = _string(node.child_by_field_name("path"))
        alias = _text(node.child_by_field_name("name")) or spec.rsplit("/", 1)[-1]
        files = self._go_package(f.path, spec)
        if alias not in ("_", "."):
            scan.bound[alias] = _Bound(files, None)
        scan.imported.extend((node.start_point.row + 1, p) for p in files or ())

    # -- uses ------------------------------------------------------------------------------------------
    def _imports(self, scan: _Scan) -> list[Use]:
        """The files a file imports, and the definitions its imports name."""
        out = [Use(line, "imports", posixpath.basename(p), (file_key(p),)) for line, p in scan.imported]
        for line, path, name in scan.named:
            found = [d for d in self.index.named((path,), name) if d.kind != "method"]
            if found:
                out.append(Use(line, "imports", name, tuple(d.key for d in found), len(found) == 1))
        return out

    def uses(self, f: IndexedFile) -> list[Use]:
        scan = self._scan(f)
        rules = _RULES.get(family(f.lang.language) or "", _Rules())
        scope = (f.path,)
        if rules.package_scope:
            scope = self._go_files(posixpath.dirname(f.path), f.path) or scope
        out = self._imports(scan)
        for ref in [*f.refs, *scan.refs]:
            use = self._use(ref, f, scan.bound, rules, scope)
            if use is not None:
                out.append(use)
        return out

    def _use(
        self, ref: Ref, f: IndexedFile, bound: dict[str, _Bound], rules: _Rules, scope: tuple[str, ...]
    ) -> Use | None:
        edge = _EDGES.get(ref.kind, "references")
        if ref.receiver is None:
            return self._bare(ref, edge, bound, rules, scope)
        return self._member(ref, edge, f, bound, rules)

    def _in(self, ref: Ref, edge: EdgeKind, files: tuple[str, ...], name: str, methods: bool) -> Use | None:
        """A use of `name` as defined in `files`: certain when one definition there has the name."""
        found = [d for d in self.index.named(files, name) if methods or d.kind != "method"]
        if not found:
            return None
        return Use(ref.line, edge, ref.name, tuple(d.key for d in found), len(found) == 1, end=ref.end_line)

    def _through(self, ref: Ref, edge: EdgeKind, b: _Bound, name: str) -> Use | None:
        """A use of something an import brought in. A file that does not define the name stands for it."""
        if b.files is None:
            return None
        found = self._in(ref, edge, b.files, name, methods=False)
        if found is not None or len(b.files) != 1:
            return found
        return Use(ref.line, edge, ref.name, (file_key(b.files[0]),), end=ref.end_line)

    def _bare(
        self, ref: Ref, edge: EdgeKind, bound: dict[str, _Bound], rules: _Rules, scope: tuple[str, ...]
    ) -> Use | None:
        b = bound.get(ref.name)
        if b is not None:
            return self._through(ref, edge, b, b.name or ref.name)
        local = self._in(ref, edge, scope, ref.name, methods=not rules.package_scope)
        if local is not None:
            return local
        return None if ref.name in rules.builtins else Use(ref.line, edge, ref.name, end=ref.end_line)

    def _member(
        self, ref: Ref, edge: EdgeKind, f: IndexedFile, bound: dict[str, _Bound], rules: _Rules
    ) -> Use | None:
        receiver = ref.receiver or ""
        if receiver in rules.self_names:
            return self._in(ref, edge, (f.path,), ref.name, methods=True) or Use(
                ref.line, edge, ref.name, end=ref.end_line
            )
        b = bound.get(receiver)
        if b is not None and b.name is None:
            return self._through(ref, edge, b, ref.name)
        if (b is not None and b.files is None) or receiver in rules.globals:
            return None
        return Use(ref.line, edge, ref.name, end=ref.end_line)


def _js_import_names(node: ts.Node) -> Iterator[tuple[str, str | None]]:
    """(local name, exported name) for each name an import statement binds; None is the whole module."""
    for part in _walk(node):
        if part.type == "import_specifier":
            name = _text(part.child_by_field_name("name"))
            yield _text(part.child_by_field_name("alias")) or name, name
        elif part.type == "namespace_import":
            yield _text(part.named_children[0]) if part.named_children else "", None
        elif part.type == "import_clause":
            for child in part.children:
                if child.type == "identifier":  # the default export, whatever the module calls it
                    yield _text(child), None


def _js_pattern_names(target: ts.Node | None) -> Iterator[tuple[str, str | None]]:
    """`const X = require(...)` binds the module; `const {a, b: c} = require(...)` binds names from it."""
    if target is None:
        return
    if target.type == "identifier":
        yield _text(target), None
        return
    for part in target.named_children:
        if part.type == "shorthand_property_identifier_pattern":
            yield _text(part), _text(part)
        elif part.type == "pair_pattern":
            yield _text(part.child_by_field_name("value")), _text(part.child_by_field_name("key"))
