"""Pieces: the numbered parts of one document, and the Markdown file that holds them.

A piece is written as a level-2 heading with its number, one list line for each fact about it, and its text as a
block quote. Every line of the text starts with ">", so nothing a document says can pass for a heading, a fact
or a property.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from . import Problem

# In the order they are written. "at" is the heading path, or the sheet, the piece stands under.
FACTS = ("kind", "at", "page", "row", "number", "id", "status", "by", "hidden", "from_picture", "picture", "fingerprint")


@dataclass
class Piece:
    text: str
    facts: dict = field(default_factory=dict)
    n: int = 0
    image: bytes | None = None  # a picture's bytes, between reading a document and saving it

    @property
    def label(self) -> str:
        return f"p{self.n}"

    def get(self, name: str) -> str:
        return self.facts.get(name, "")


# Characters that draw nothing. The joiners U+200C and U+200D stay: Persian, Indic scripts and emoji need them.
_INVISIBLE = re.compile("[\u00ad\u061c\u180e\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff\ufff9-\ufffb\U000e0000-\U000e007f]")
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_SPACES = re.compile("[ \t\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]+")


def tidy(text: str) -> tuple[str, int]:
    """The text with its spaces made regular and its invisible characters gone, and how many of those there were."""
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n").replace("\u2028", "\n").replace("\u2029", "\n"))
    text, gone = _INVISIBLE.subn("", text)
    text = _CONTROL.sub("", text)
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out), gone


def one_line(text: str, limit: int = 0) -> str:
    text = " ".join(text.split())
    if limit and len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


OWN_ID = r"[A-Z][A-Z0-9]{1,9}(?:[-_][A-Z][A-Z0-9]{0,9}){0,3}[-_]\d{1,7}(?:\.\d+)*"
_STARTS_WITH_ID = re.compile(rf"[\[(]?({OWN_ID})[\])]?(?=$|[\s:.,;)\]–—-])")

ID_COLUMNS = ("document key", "issue key", "key", "requirement id", "req id", "req. id", "item id", "id", "ref", "reference", "global id")
STATUS_COLUMNS = ("status", "workflow status", "item status", "approval status", "state", "workflow state")
# Columns an export fills in anew each time. A change in one alone is not a change of the requirement.
BOOKKEEPING = {
    "last viewed", "updated", "modified", "modified date", "last modified", "last modified date", "last updated", "date modified",
    "last activity", "last activity date", "modified by", "last modified by", "votes", "watchers", "work ratio", "# of comments", "comment count",
}


def struck(text: str) -> str:
    """The text marked as crossed out: it no longer holds, and it must not read as if it did."""
    text = bare(text)
    words = text.strip()  # a mark next to a space marks nothing in Markdown
    return text.replace(words, f"~~{words}~~", 1) if words else text


def bare(text: str) -> str:
    return text.replace("~~", "")


def run_together(text: str) -> str:
    """The text with crossed-out parts that follow each other as one."""
    return re.sub(r"~~([ \t]*)~~", r"\1", text)


def _column(headers: list[str], names: tuple[str, ...], wanted: str = "") -> int | None:
    plain = [one_line(bare(h)).casefold() for h in headers]
    for name in (wanted.casefold(),) if wanted else names:
        if name in plain:
            return plain.index(name)
    return None


class Cutter:
    """Takes what a document reader finds, in order, and cuts it into pieces."""

    def __init__(self, id_column: str = "", status_column: str = ""):
        self.pieces: list[Piece] = []
        self.notes: list[str] = []
        self.date = ""  # the document's own date, when the file holds one
        self.title = ""
        self._headings: list[tuple[int, str]] = []
        self._id_column, self._status_column = id_column, status_column
        self._invisible = 0
        self._left_out: Counter = Counter()

    # -- what readers call

    def heading(self, level: int, text: str, **facts) -> None:
        text = self._tidy(text)
        if not text:
            return
        while self._headings and self._headings[-1][0] >= level:
            self._headings.pop()
        self._add(text, kind="heading", **facts)
        self._headings.append((level, one_line(text, 80)))

    def section(self, name: str) -> None:
        """Start a part that has a name but no heading of its own, such as a sheet."""
        self._headings = [(0, one_line(name, 80))] if name else []

    def text(self, text: str, **facts) -> None:
        text = self._tidy(text)
        if text:
            self._add(text, **facts)

    def picture(self, image: bytes | None, name: str, alt: str = "", **facts) -> None:
        alt = self._tidy(alt)
        if image is not None:
            facts["fingerprint"] = hashlib.sha256(image).hexdigest()[:12]
        self._add(alt or f"Picture: {one_line(name) or 'no name'}", kind="picture", picture=name, **facts)
        self.pieces[-1].image = image

    def table(self, rows: list[list[str]], header: bool | None = None, rows_facts: list[dict] | None = None, extras=None, sheet: bool = False) -> None:
        """One piece for each row. header None means: work out whether the first row names the columns.

        extras(row number) is called after each row's piece, for the pictures and notes that stand in that row.
        """
        rows = [[self._tidy(cell) for cell in row] for row in rows]
        width = max((len(r) for r in rows), default=0)
        rows = [r + [""] * (width - len(r)) for r in rows]
        facts = rows_facts or [{} for _ in rows]
        after = extras or (lambda _: None)
        if self._record(rows, facts, after):
            return
        start = self._header_row(rows, sheet) if header is None else (0 if header else None)
        names: list[str] = []
        id_at = status_at = None
        if start is not None:
            names = rows[start]
            id_at = _column(names, ID_COLUMNS, self._id_column)
            status_at = _column(names, STATUS_COLUMNS, self._status_column)
        for i, row in enumerate(rows):
            if not any(row):
                after(i)
                continue
            own = dict(facts[i])
            if start is None or i <= start:
                text = " | ".join(one_line(c) for c in row if c)
                if i == start:
                    own["kind"] = "column names"
            else:
                text = "\n".join(f"{one_line(names[c])}: {v}" if names[c] else v for c, v in enumerate(row) if v)
                if id_at is not None and row[id_at]:
                    own["id"] = one_line(bare(row[id_at]), 60)
                if status_at is not None and row[status_at]:
                    own["status"] = one_line(row[status_at], 60)
            self._add(text, **own)
            after(i)
        if sheet and start is not None and len(rows) > start + 1:
            shown = ", ".join(one_line(n) for n in names if n)
            missing = [what for what, at, wanted in (("the rows' own IDs (--id-column)", id_at, self._id_column), ("a status (--status-column)", status_at, self._status_column)) if at is None]
            if missing:
                where = f" of the sheet {self._headings[0][1]!r}" if self._headings else ""
                self.note(f"No column{where} was recognised as {' or '.join(missing)}. Its columns: {one_line(shown, 300)}")

    def note(self, text: str) -> None:
        """Say something was not converted."""
        text = one_line(text)
        if text not in self.notes:
            self.notes.append(text)

    def left_out(self, what: str, count: int = 1) -> None:
        """Count something that was not converted; done() writes one note for each kind."""
        self._left_out[what] += count

    def links(self, addresses: list[str], text: str) -> None:
        """Count the links whose address the text around them does not show."""
        shown = "".join(text.split())
        for address in addresses:
            if address and re.sub(r"^[A-Za-z][\w+.-]*:/*|/$", "", address) not in shown:
                self.left_out("Links whose address is not in the pieces; the file has it")

    def done(self) -> None:
        self._ids_in_text()
        for what, count in self._left_out.items():
            self.note(f"{what}: {count}")
        if self._invisible:
            self.note(f"Characters that draw nothing on a screen, left out of the pieces: {self._invisible}")
        for i, piece in enumerate(self.pieces, 1):
            piece.n = i

    # -- how it decides

    def _tidy(self, text: str) -> str:
        text, gone = tidy(text)
        self._invisible += gone
        return text

    def _add(self, text: str, **facts) -> None:
        at = " > ".join(name for _, name in self._headings)
        kept = {k: one_line(str(v)) for k, v in {"at": at, **facts}.items() if v not in ("", None, False)}
        self.pieces.append(Piece(text, {k: kept[k] for k in FACTS if k in kept}))

    def _record(self, rows: list[list[str]], facts: list[dict], after) -> bool:
        """A two-column table that names its fields down the side and holds one requirement is one piece."""
        if len(rows) < 2 or any(len(r) != 2 or not r[0] for r in rows):
            return False
        names = [r[0].rstrip(":") for r in rows]
        id_at = _column(names, ID_COLUMNS, self._id_column)
        if id_at is None or not re.fullmatch(OWN_ID, one_line(bare(rows[id_at][1]))):
            return False
        status_at = _column(names, STATUS_COLUMNS, self._status_column)
        own = {**facts[0], "id": bare(rows[id_at][1])}
        if status_at is not None:
            own["status"] = rows[status_at][1]
        self._add("\n".join(f"{one_line(n)}: {r[1]}" for n, r in zip(names, rows) if r[1]), **own)
        for i in range(len(rows)):
            after(i)
        return True

    def _header_row(self, rows: list[list[str]], sheet: bool) -> int | None:
        """The row that names the columns, or None. An export can put a title and a filter above it."""
        width = max((sum(1 for c in r if c) for r in rows), default=0)
        if width < 2 or len(rows) < 2:
            return None
        for i, row in enumerate(rows[:15] if sheet else rows[:1]):
            filled = [c for c in row if c]
            known = _column(row, ID_COLUMNS, self._id_column) is not None or _column(row, STATUS_COLUMNS, self._status_column) is not None
            words = all(not re.fullmatch(r"[\d\s.,:/%+-]+", c) and len(c) <= 60 for c in filled)
            distinct = len({c.casefold() for c in filled}) == len(filled)
            if known and len(filled) >= 2 and words:
                return i
            # Two columns without known names are as likely a list of facts, "Owner | Dana", as a table with names on top.
            if (sheet or width >= 3) and len(filled) >= max(2, 0.8 * width) and words and distinct:
                return i
        return None

    def _ids_in_text(self) -> None:
        """Give a piece the ID its text starts with, when the document uses that prefix for more than one ID.

        "REQ-12" and "REQ-13" are such a pair. "ISO-8601" at the start of one sentence is not.
        """
        found: dict[int, str] = {}
        prefixes: dict[str, set] = {}
        for i, piece in enumerate(self.pieces):
            numbered = _STARTS_WITH_ID.match(piece.get("number"))
            match = numbered or _STARTS_WITH_ID.match(bare(piece.text))
            if match and not piece.get("id") and piece.get("kind") in ("", "heading"):
                found[i] = match[1]
                prefixes.setdefault(re.split(r"[-_]\d", match[1])[0], set()).add(match[1])
        for i, own in found.items():
            if len(prefixes[re.split(r"[-_]\d", own)[0]]) > 1:
                facts = {**self.pieces[i].facts, "id": own}
                self.pieces[i].facts = {k: facts[k] for k in FACTS if k in facts}


# -- the file

# Obsidian and other readers take "<closed>" for a tag and show nothing. The backslash makes them show it.
def _shown(line: str) -> str:
    return re.sub(r"(\\*)<(?=[A-Za-z/!?])", lambda m: m[1] * 2 + "\\<", line)


def _meant(line: str) -> str:
    return re.sub(r"(\\+)<(?=[A-Za-z/!?])", lambda m: "\\" * (len(m[1]) // 2) + "<", line)


def render(piece: Piece) -> str:
    out = [f"## {piece.label}"]
    out += [f"- {name}: {value}" for name, value in piece.facts.items()]
    if piece.get("picture"):
        name = piece.get("picture").rsplit("/", 1)[-1]
        out.append(f"\n![[{name}{'#page=' + piece.get('page') if name.endswith('.pdf') else ''}]]")
    out.append("")
    out += [("> " + _shown(line)).rstrip() for line in piece.text.split("\n")]
    return "\n".join(out) + "\n"


_PIECE = re.compile(r"^## p(\d+)$", re.M)


def parse(body: str) -> list[Piece]:
    starts = list(_PIECE.finditer(body))
    pieces = []
    for start, end in zip(starts, starts[1:] + [None]):
        facts, text = {}, []
        for line in body[start.end(): end.start() if end else len(body)].split("\n"):
            if line.startswith(">"):
                text.append(_meant(line[2:]))
            elif line.startswith("- ") and ": " in line and not text:
                name, value = line[2:].split(": ", 1)
                facts[name] = value
        pieces.append(Piece("\n".join(text), facts, int(start[1])))
    return pieces


def ranges(numbers) -> str:
    """{1, 2, 3, 7} as "p1-p3, p7"."""
    out: list[list[int]] = []
    for n in sorted(numbers):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(f"p{a}" if a == b else f"p{a}-p{b}" for a, b in out)


def read_ranges(text: str) -> set[int]:
    numbers: set[int] = set()
    for part in filter(None, re.split(r"[,\s]+", text.strip())):
        match = re.fullmatch(r"p?(\d+)(?:-p?(\d+))?", part)
        if not match:
            raise Problem(f"{part!r} is not a piece or a range of pieces such as p12 or p1-p40.")
        numbers |= set(range(int(match[1]), int(match[2] or match[1]) + 1))
    return numbers
