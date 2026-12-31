"""Tier-1 extras for Python: resolved imports and inheritance via `ast`."""

import ast
import sqlite3

from explain_this.store.queries import add_edge, node_by_key, nodes_named


def _module_file(module: str, files: set[str]) -> str | None:
    base = module.replace(".", "/")
    for candidate in (f"{base}.py", f"{base}/__init__.py"):
        if candidate in files:
            return candidate
    return None


def _imports(tree: ast.Module, files: set[str]) -> list[str]:
    targets: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets += [t for a in node.names if (t := _module_file(a.name, files))]
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.level == 0
            and (t := _module_file(node.module, files))
        ):
            targets.append(t)
    return targets


def _base_name(base: ast.expr) -> str | None:
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute):
        return base.attr
    return None


def _link_class(store: sqlite3.Connection, class_id: int, bases: list[str], preferred: set[str]) -> None:
    for name in bases:
        candidates = [r for r in nodes_named(store, name) if r["kind"] == "class"]
        near = [r for r in candidates if r["path"] in preferred]
        chosen, method = (near, "ast_resolved") if near else (candidates, "ast_name_match")
        for r in chosen:
            add_edge(store, class_id, int(r["id"]), "inherits", method, 1.0 / len(chosen))


def _link_bases(store: sqlite3.Connection, path: str, tree: ast.Module, imported: list[str]) -> None:
    preferred = {path, *imported}
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        row = node_by_key(store, f"{path}::{cls.name}@L{cls.lineno}")
        if row is not None:
            bases = [b for b in map(_base_name, cls.bases) if b]
            _link_class(store, int(row["id"]), bases, preferred)


def _link_imports(store: sqlite3.Connection, path: str, imported: list[str]) -> None:
    src = node_by_key(store, f"file:{path}")
    if src is None:
        return
    for target in imported:
        dst = node_by_key(store, f"file:{target}")
        if dst is not None:
            add_edge(store, int(src["id"]), int(dst["id"]), "imports", "ast_resolved")


def add_edges(store: sqlite3.Connection, sources: dict[str, str]) -> None:
    files = set(sources)
    for path, text in sources.items():
        try:
            tree = ast.parse(text, filename=path)
        except SyntaxError:
            continue
        imported = _imports(tree, files)
        _link_imports(store, path, imported)
        _link_bases(store, path, tree, imported)
