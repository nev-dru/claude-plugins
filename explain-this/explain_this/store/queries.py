import json
import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from explain_this.tokens import estimate

_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")


@dataclass(frozen=True)
class NodeIn:
    layer: str
    kind: str
    key: str
    name: str | None = None
    title: str | None = None
    signature: str | None = None
    body: str | None = None
    summary: str | None = None
    path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    attrs: dict[str, object] | None = None
    method: str = "det"


def upsert_source(
    conn: sqlite3.Connection, kind: str, uri: str, content_hash: str, parser: str
) -> tuple[int, bool]:
    row = conn.execute("SELECT id, content_hash FROM sources WHERE uri = ?", (uri,)).fetchone()
    now = datetime.now(UTC).isoformat()
    if row is None:
        cur = conn.execute(
            "INSERT INTO sources(kind, uri, content_hash, parser, indexed_at) VALUES (?, ?, ?, ?, ?)",
            (kind, uri, content_hash, parser, now),
        )
        assert cur.lastrowid is not None
        return cur.lastrowid, True
    source_id = int(row["id"])
    if row["content_hash"] == content_hash:
        return source_id, False
    conn.execute("DELETE FROM nodes WHERE source_id = ?", (source_id,))
    conn.execute(
        "UPDATE sources SET content_hash = ?, parser = ?, indexed_at = ? WHERE id = ?",
        (content_hash, parser, now, source_id),
    )
    return source_id, True


def add_node(conn: sqlite3.Connection, source_id: int | None, node: NodeIn) -> int:
    attrs = json.dumps(node.attrs) if node.attrs else None
    tokens = estimate(node.body or "")
    row = conn.execute(
        """INSERT INTO nodes(source_id, layer, kind, key, name, title, signature, body, summary, path,
                             start_line, end_line, token_count, attrs, method)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET
             source_id=excluded.source_id, layer=excluded.layer, kind=excluded.kind, name=excluded.name,
             title=excluded.title, signature=excluded.signature, body=excluded.body, summary=excluded.summary,
             path=excluded.path, start_line=excluded.start_line, end_line=excluded.end_line,
             token_count=excluded.token_count, attrs=excluded.attrs, method=excluded.method
           RETURNING id""",
        (
            source_id,
            node.layer,
            node.kind,
            node.key,
            node.name,
            node.title,
            node.signature,
            node.body,
            node.summary,
            node.path,
            node.start_line,
            node.end_line,
            tokens,
            attrs,
            node.method,
        ),
    ).fetchone()
    return int(row[0])


def add_edge(
    conn: sqlite3.Connection,
    src: int,
    dst: int,
    kind: str,
    method: str,
    confidence: float = 1.0,
    lines: list[tuple[int, int]] | None = None,
) -> None:
    """`lines` are where the source's file writes each use an edge stands for: (first line, last line)."""
    if src == dst:
        return
    conn.execute(
        "INSERT OR IGNORE INTO edges(src, dst, kind, method, confidence, lines) VALUES (?, ?, ?, ?, ?, ?)",
        (src, dst, kind, method, confidence, json.dumps(lines) if lines else None),
    )


def add_unresolved(conn: sqlite3.Connection, src: int, name: str, ref_kind: str, line: int) -> None:
    conn.execute(
        "INSERT INTO unresolved_refs(src_node, name, ref_kind, line) VALUES (?, ?, ?, ?)",
        (src, name, ref_kind, line),
    )


def node_by_key(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute("SELECT * FROM nodes WHERE key = ?", (key,)).fetchone()
    return row


def node_by_id(conn: sqlite3.Connection, node_id: int) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
    return row


def nodes_named(conn: sqlite3.Connection, name: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM nodes WHERE name = ? AND layer = 'structure' "
        "AND kind NOT IN ('file', 'hunk', 'passage')",
        (name,),
    ).fetchall()


def fts_search(conn: sqlite3.Connection, query: str, limit: int = 50) -> list[int]:
    tokens = list(dict.fromkeys(_TOKEN.findall(query)))
    if not tokens:
        return []
    match = " OR ".join(f'"{t}"' for t in tokens)
    rows = conn.execute(
        "SELECT rowid FROM nodes_fts WHERE nodes_fts MATCH ? "
        "ORDER BY bm25(nodes_fts, 10, 5, 3, 2, 1) LIMIT ?",
        (match, limit),
    ).fetchall()
    return [int(r[0]) for r in rows]


def edges_of(
    conn: sqlite3.Connection, node_ids: Iterable[int], kinds: Iterable[str], direction: Literal["out", "in"]
) -> list[tuple[int, int, str]]:
    ids, kind_list = list(node_ids), list(kinds)
    if not ids or not kind_list:
        return []
    near, far = ("src", "dst") if direction == "out" else ("dst", "src")
    sql = (
        f"SELECT {near}, {far}, kind FROM edges WHERE {near} IN ({','.join('?' * len(ids))}) "
        f"AND kind IN ({','.join('?' * len(kind_list))}) AND status IN ('auto','accepted') "
        f"ORDER BY {near}, kind, {far}"
    )
    return [(int(r[0]), int(r[1]), str(r[2])) for r in conn.execute(sql, (*ids, *kind_list))]


def stats(conn: sqlite3.Connection) -> dict[str, int]:
    out: dict[str, int] = {}
    for table in ("sources", "nodes", "edges", "unresolved_refs", "lessons"):
        out[table] = int(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
    return out
