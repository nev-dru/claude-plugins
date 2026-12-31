"""Build-time rendering: cited files → escaped per-line HTML, citations → line anchors."""

import html
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from pygments import lex
from pygments.lexer import Lexer
from pygments.lexers import get_lexer_by_name, get_lexer_for_filename  # pyright: ignore[reportUnknownVariableType]
from pygments.token import Comment, Keyword, Name, Number, Operator, String
from pygments.token import _TokenType as TokenType  # pyright: ignore[reportPrivateUsage]  (stub-only name)
from pygments.util import ClassNotFound

from explain_this.adapters.git import WORKTREE, read_file
from explain_this.models import Lesson
from explain_this.store.queries import node_by_key

_CLASSES = (
    (Comment, "t-c"),
    (String, "t-s"),
    (Keyword, "t-k"),
    (Number, "t-m"),
    (Name.Function, "t-f"),
    (Name.Class, "t-f"),
    (Operator, "t-o"),
)


@dataclass(frozen=True)
class View:
    id: str
    path: str
    rev: str
    side: str
    first_line: int
    lines: list[str]
    readable: bool = True


@dataclass(frozen=True)
class Anchor:
    view: str
    start: int
    end: int


def anchor_key(unit_id: str, quote: str) -> str:
    return unit_id + "\u0000" + quote


def quote_lines(body: str, unit_start: int, quote: str) -> tuple[int, int]:
    at = body.find(quote)
    if at < 0:
        return unit_start, unit_start + max(body.count("\n") - (1 if body.endswith("\n") else 0), 0)
    start = unit_start + body.count("\n", 0, at)
    return start, start + quote.rstrip("\n").count("\n")


def _lexer(path: str) -> Lexer:
    try:
        lexer: Lexer = get_lexer_for_filename(path, stripnl=False, ensurenl=False)  # pyright: ignore[reportUnknownVariableType]
        return lexer
    except ClassNotFound:
        fallback: Lexer = get_lexer_by_name("text", stripnl=False, ensurenl=False)
        return fallback


def _css(ttype: TokenType) -> str | None:
    return next((cls for parent, cls in _CLASSES if ttype in parent), None)


def highlight(path: str, text: str) -> list[str]:
    lines: list[str] = [""]
    for ttype, value in lex(text, _lexer(path)):
        cls = _css(ttype)
        for i, piece in enumerate(value.split("\n")):
            if i:
                lines.append("")
            if piece:
                esc = html.escape(piece, quote=False)
                lines[-1] += f'<span class="{cls}">{esc}</span>' if cls else esc
    if text.endswith("\n"):
        lines.pop()
    return lines


@dataclass
class _Cited:
    path: str
    rev: str
    side: str
    lines: set[int]


def _file_text(repo: Path, path: str, rev: str) -> str | None:
    """The file at the cited rev, or None. Never falls back to today's file: the anchors were computed
    against the cited rev, so another version would put highlights on the wrong lines."""
    data = read_file(repo, path, WORKTREE if rev.startswith("wt-") else rev)
    return None if data is None else data.decode("utf-8", errors="replace")


def _collect(
    conn: sqlite3.Connection, lesson: Lesson
) -> tuple[dict[str, _Cited], dict[str, tuple[str, int, int]]]:
    cited: dict[str, _Cited] = {}
    spans: dict[str, tuple[str, int, int]] = {}
    for _, c in lesson.all_citations():
        row = node_by_key(conn, c.unit_id)
        if row is None or not row["path"]:
            continue
        attrs = json.loads(row["attrs"] or "{}")
        rev, side = str(attrs.get("rev", "")), str(attrs.get("side", "new"))
        vid = f"{row['path']}@{rev}"
        start, end = quote_lines(str(row["body"] or ""), int(row["start_line"] or 1), c.quote)
        entry = cited.setdefault(vid, _Cited(str(row["path"]), rev, side, set()))
        entry.lines.update(range(start, end + 1))
        spans[anchor_key(c.unit_id, c.quote)] = (vid, start, end)
    return cited, spans


def build_views(
    conn: sqlite3.Connection, repo: Path, lesson: Lesson, max_lines: int = 1500, margin: int = 80
) -> tuple[dict[str, View], dict[str, Anchor]]:
    cited, spans = _collect(conn, lesson)
    views: dict[str, View] = {}
    for n, (vid, c) in enumerate(sorted(cited.items())):
        text = _file_text(repo, c.path, c.rev)
        lines = highlight(c.path, text or "")
        first = 1
        if len(lines) > max_lines:
            first = max(min(c.lines) - margin, 1)
            last = min(max(c.lines) + margin, len(lines))
            lines = lines[first - 1 : last]
        views[vid] = View(f"v{n}", c.path, c.rev, c.side, first, lines, readable=text is not None)
    anchors = {k: Anchor(views[vid].id, s, e) for k, (vid, s, e) in spans.items() if vid in views}
    return {v.id: v for v in views.values()}, anchors
