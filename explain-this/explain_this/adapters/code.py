"""Code adapter: git range → hunk units + symbols + edges, any language."""

import hashlib
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from explain_this.adapters import AdaptReport, python_ast, ts_resolve
from explain_this.adapters.git import ChangeSet, Hunk, read_file, resolve_changes, rev_label, tracked_files
from explain_this.adapters.langs import LangInfo, classify
from explain_this.adapters.links import IndexedFile, Link, SymbolIndex, Use, link
from explain_this.adapters.roles import is_test_path
from explain_this.adapters.secrets import SECRET_REASON, is_secret_like
from explain_this.adapters.tags import Ref, Symbol, extract, qualified
from explain_this.store.db import set_meta
from explain_this.store.queries import NodeIn, add_edge, add_node, add_unresolved, upsert_source

__all__ = ["MAX_BYTES", "CodeAdapter", "is_test_path", "skip_reason"]

MAX_BYTES = 512_000  # a larger file is not read: it is generated or data, not code a person wrote


@dataclass
class _Edges:
    """The edges one file's uses make. Several uses can join the same two nodes: the edge keeps every use's
    lines and the surest way any of them was made."""

    found: dict[tuple[int, int, str], tuple[float, str, set[tuple[int, int]]]] = field(
        default_factory=dict[tuple[int, int, str], tuple[float, str, set[tuple[int, int]]]]
    )

    def add(self, src: int, made: Link, kind: str | None = None) -> None:
        for dst in made.targets:
            key = (src, dst, kind or made.edge)
            confidence, method, spans = self.found.get(key, (0.0, made.method, set[tuple[int, int]]()))
            if made.confidence > confidence:
                confidence, method = made.confidence, made.method
            self.found[key] = (confidence, method, spans | {made.span})

    def write(self, store: sqlite3.Connection) -> None:
        for (src, dst, kind), (confidence, method, spans) in self.found.items():
            add_edge(store, src, dst, kind, method, confidence, sorted(spans))


def _readable_hunks(hunks: list[Hunk], report: AdaptReport) -> dict[str, list[Hunk]]:
    """Hunks by path, without secret-like files: deleted or renamed ones too (their old side is a secret)."""
    by_path: dict[str, list[Hunk]] = defaultdict(list)
    for h in hunks:
        if not (is_secret_like(h.path) or is_secret_like(h.old_path)):
            by_path[h.path].append(h)
        elif (h.path, SECRET_REASON) not in report.skipped:
            report.skipped.append((h.path, SECRET_REASON))
    return by_path


def skip_reason(data: bytes, max_bytes: int) -> str | None:
    if len(data) > max_bytes:
        return f"too large ({len(data)} bytes)"
    if b"\0" in data[:8192]:
        return "binary"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return "not utf-8"
    return None


def _lines(text: str, start: int, end: int) -> str:
    """Lines start..end counting only `\n`, as git does (str.splitlines also splits on \f, \x85, ...)."""
    parts = text.split("\n")
    chunk = parts[start - 1 : end]
    if not chunk:
        return ""
    out = "\n".join(chunk)
    return out + "\n" if end < len(parts) else out


class CodeAdapter:
    kind = "code"

    def __init__(self, repo: Path, rev_range: str | None = None, max_bytes: int = MAX_BYTES) -> None:
        self.repo = repo
        self.rev_range = rev_range
        self.max_bytes = max_bytes

    def load(self, source: str, store: sqlite3.Connection) -> AdaptReport:
        cs = resolve_changes(Path(source), self.rev_range)
        report = AdaptReport(source=source, head=cs.head, base=cs.base)
        store.execute("BEGIN")
        try:
            store.execute("DELETE FROM nodes WHERE kind = 'hunk'")
            files = self._index_files(cs, store, report)
            self._drop_stale(store, set(files))
            links = self._link_uses(files, store)
            self._add_hunks(cs, files, links, store, report)
            self._flag_signature_changes(cs, files, store, report)
            set_meta(store, "indexed_commit", cs.head_sha)
            set_meta(store, "indexed_base", cs.base or "")
            set_meta(store, "indexed_head", cs.head)
        except BaseException:
            store.execute("ROLLBACK")
            raise
        store.execute("COMMIT")
        report.nodes = int(store.execute("SELECT count(*) FROM nodes").fetchone()[0])
        report.edges = int(store.execute("SELECT count(*) FROM edges").fetchone()[0])
        return report

    @staticmethod
    def _drop_stale(store: sqlite3.Connection, indexed: set[str]) -> None:
        """A store mirrors one change: forget files not indexed in this run (untracked, now binary, too
        large, symlinks, unreadable). Earlier hunks are deleted at the start of `load`."""
        gone = [
            r[0]
            for r in store.execute("SELECT uri FROM sources WHERE kind = 'repo_file'")
            if r[0] not in indexed
        ]
        store.executemany("DELETE FROM sources WHERE uri = ?", [(u,) for u in gone])

    # -- indexing every tracked file (so unchanged dependencies are in the graph) ----------------
    def _index_files(
        self, cs: ChangeSet, store: sqlite3.Connection, report: AdaptReport
    ) -> dict[str, IndexedFile]:
        files: dict[str, IndexedFile] = {}
        changed = set(cs.changed)
        for path in tracked_files(cs.repo, cs.head):
            if is_secret_like(path):
                if path in changed:
                    report.skipped.append((path, SECRET_REASON))
                continue
            data = read_file(cs.repo, path, cs.head)
            if data is None:
                continue
            reason = skip_reason(data, self.max_bytes)
            if reason:
                if path in changed:
                    report.skipped.append((path, reason))
                continue
            text = data.decode("utf-8")
            lang = classify(path, text.split("\n", 1)[0])
            if lang.hint:
                report.hints.add(lang.hint)
            if path in changed:
                report.files[path] = lang.tier
            files[path] = self._index_file(store, cs, path, data, lang)
        return files

    def _index_file(
        self, store: sqlite3.Connection, cs: ChangeSet, path: str, data: bytes, lang: LangInfo
    ) -> IndexedFile:
        digest = hashlib.sha256(data).hexdigest()
        source_id, _changed = upsert_source(store, "repo_file", path, digest, f"tier{lang.tier}")
        store.execute(
            "DELETE FROM unresolved_refs WHERE src_node IN (SELECT id FROM nodes WHERE source_id = ?)",
            (source_id,),
        )
        file_id = add_node(
            store,
            source_id,
            NodeIn(
                layer="structure",
                kind="file",
                key=f"file:{path}",
                name=Path(path).name,
                path=path,
                attrs={"language": lang.language, "tier": lang.tier},
            ),
        )
        symbols: list[Symbol] = []
        refs: list[Ref] = []
        if lang.tier in (1, 2) and lang.language:
            symbols, refs = extract(lang.language, data)
        rev = rev_label(cs.head, data)
        ids: dict[Symbol, int] = {}
        for s in symbols:
            ids[s] = add_node(
                store,
                source_id,
                NodeIn(
                    layer="structure",
                    kind=s.kind,
                    key=f"{path}::{s.name}@L{s.start_line}",
                    name=s.name,
                    signature=s.signature,
                    body=s.text,
                    path=path,
                    start_line=s.start_line,
                    end_line=s.end_line,
                    attrs={"rev": rev, "language": lang.language, "tier": lang.tier},
                    method="det:tree-sitter",
                ),
            )
            add_edge(store, file_id, ids[s], "contains", "parser")
        return IndexedFile(path, data.decode("utf-8"), lang, symbols, refs, ids, file_id)

    # -- uses: what each file calls, references, inherits and imports ------------------------------------
    @staticmethod
    def _enclosing(f: IndexedFile, line: int) -> int:
        best: tuple[int, int] | None = None
        for s, node_id in f.symbol_ids.items():
            if s.start_line <= line <= s.end_line:
                span = s.end_line - s.start_line
                if best is None or span < best[0]:
                    best = (span, node_id)
        return best[1] if best else f.file_id

    def _link_uses(self, files: dict[str, IndexedFile], store: sqlite3.Connection) -> dict[str, list[Link]]:
        """Every link is rebuilt on each load: a definition added in one file can turn another file's only
        match into one of two, and a store written before links knew languages still holds the old ones."""
        store.execute(
            "DELETE FROM edges WHERE kind IN ('calls', 'references', 'inherits', 'imports', 'tests')"
        )
        index = SymbolIndex(files)
        python = python_ast.Project({p: f.text for p, f in files.items() if f.lang.language == "python"})
        other = ts_resolve.Resolver(index)
        out: dict[str, list[Link]] = {}
        for f in files.values():
            uses = python_ast.uses(python, f.path) if f.lang.language == "python" else None
            out[f.path] = self._link_file(f, other.uses(f) if uses is None else uses, index, store)
        return out

    def _link_file(
        self, f: IndexedFile, uses: list[Use], index: SymbolIndex, store: sqlite3.Connection
    ) -> list[Link]:
        testing = is_test_path(f.path)
        links: list[Link] = []
        edges = _Edges()
        for use in uses:
            src = f.file_id if use.edge == "imports" else self._enclosing(f, use.line)
            made = link(index, f, use)
            if made is None:
                add_unresolved(store, src, use.name, use.edge, use.line)
                continue
            links.append(made)
            edges.add(src, made)
            if testing and use.edge != "imports":
                edges.add(src, made, "tests")
        edges.write(store)
        return links

    # -- hunk units ---------------------------------------------------------------------------------
    def _add_hunks(
        self,
        cs: ChangeSet,
        files: dict[str, IndexedFile],
        links: dict[str, list[Link]],
        store: sqlite3.Connection,
        report: AdaptReport,
    ) -> None:
        skipped = {p for p, _ in report.skipped}
        for path, hunks in _readable_hunks(cs.hunks, report).items():
            if path in skipped:
                continue
            old = self._old_side(cs, path, report)
            for h in hunks:
                keys = self._add_hunk(cs, files.get(path), links.get(path, []), old, h, store)
                report.hunks += keys
                if keys:
                    report.files.setdefault(path, files[path].lang.tier if path in files else 3)

    def _old_side(self, cs: ChangeSet, path: str, report: AdaptReport) -> bytes | None:
        if cs.base is None:
            return None
        old = read_file(cs.repo, path, cs.base)
        if old is None:
            return None
        if reason := skip_reason(old, self.max_bytes):
            report.skipped.append((path, f"old side: {reason}"))
            return None
        return old

    def _add_hunk(
        self,
        cs: ChangeSet,
        f: IndexedFile | None,
        links: list[Link],
        old: bytes | None,
        h: Hunk,
        store: sqlite3.Connection,
    ) -> list[str]:
        """A replacement hunk yields two citable units: the new lines and the lines they replaced."""
        keys: list[str] = []
        if h.new_len > 0 and f is not None:
            end = h.new_start + h.new_len - 1
            unit = self._store_unit(store, h.path, f.text.encode(), cs.head, "new", h.new_start, end)
            if unit:
                keys.append(unit[0])
                self._link_hunk(f, unit[1], h.new_start, end, links, store)
        if h.old_len > 0 and old is not None and cs.base is not None:
            end = h.old_start + h.old_len - 1
            unit = self._store_unit(store, h.old_path, old, cs.base, "old", h.old_start, end)
            if unit:
                keys.append(unit[0])
        return keys

    @staticmethod
    def _store_unit(
        store: sqlite3.Connection, path: str, data: bytes, rev: str, side: str, start: int, end: int
    ) -> tuple[str, int] | None:
        body = _lines(data.decode("utf-8"), start, end)
        if not body:
            return None
        label = rev_label(rev, data)
        key = f"{path}@{label}:L{start}-{end}"
        node_id = add_node(
            store,
            None,
            NodeIn(
                layer="structure",
                kind="hunk",
                key=key,
                name=Path(path).name,
                body=body,
                path=path,
                start_line=start,
                end_line=end,
                attrs={"side": side, "rev": label},
                method="det:git",
            ),
        )
        return key, node_id

    def _link_hunk(
        self, f: IndexedFile, hunk_id: int, start: int, end: int, links: list[Link], store: sqlite3.Connection
    ) -> None:
        """Changed lines link as the code around them does: the same targets, as certain or as possible."""
        add_edge(store, self._enclosing(f, start), hunk_id, "contains", "parser")
        for s, node_id in f.symbol_ids.items():  # definitions inside the hunk
            if start <= s.start_line <= end:
                add_edge(store, hunk_id, node_id, "defines", "parser")
        edges = _Edges()
        for made in links:
            if start <= made.line <= end and made.edge != "imports":  # imports belong to the file
                edges.add(hunk_id, made)
        edges.write(store)

    # -- signature changes ---------------------------------------------------------------------------
    def _old_signatures(self, cs: ChangeSet, f: IndexedFile) -> dict[str, str]:
        if cs.base is None or f.lang.tier == 3 or not f.lang.language:
            return {}
        old = read_file(cs.repo, f.path, cs.base)
        if old is None or skip_reason(old, self.max_bytes):
            return {}
        return {qual: s.signature for s, qual in qualified(extract(f.lang.language, old)[0]).items()}

    def _flag_signature_changes(
        self, cs: ChangeSet, files: dict[str, IndexedFile], store: sqlite3.Connection, report: AdaptReport
    ) -> None:
        for f in (files[p] for p in cs.changed if p in files):
            old_sigs = self._old_signatures(cs, f)
            quals = qualified(list(f.symbol_ids))
            for s, node_id in f.symbol_ids.items():
                # A constant's first line holds its value, and a new value is not a new way to call it.
                if s.kind != "constant" and quals[s] in old_sigs and old_sigs[quals[s]] != s.signature:
                    store.execute(
                        "UPDATE nodes SET attrs = json_set(coalesce(attrs, '{}'), '$.signature_changed', "
                        "json('true'), '$.old_signature', ?) WHERE id = ?",
                        (old_sigs[quals[s]], node_id),
                    )
                    report.signature_changed.append(f"{f.path}::{s.name}@L{s.start_line}")
