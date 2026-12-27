"""HTML pages, and the web archives that Confluence and Jira save under a Word file's name."""
from __future__ import annotations

import base64
import binascii
import email
import email.policy
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import unquote, unquote_to_bytes

from . import Problem
from .pictures import kind
from .pieces import Cutter

_SKIP = {"script", "style", "head", "noscript", "template", "svg", "iframe", "object", "select", "button"}
_BLOCKS = {
    "p", "div", "li", "ul", "ol", "dl", "dt", "dd", "section", "article", "main", "header", "footer", "nav", "aside", "blockquote", "figure", "figcaption",
    "address", "details", "summary", "form", "fieldset", "hr", "body", "html", "caption",
}
_VOID = {"br", "img", "hr", "input", "meta", "link", "col", "wbr", "area", "base", "embed", "source", "track", "param"}


def read(html: str, cut: Cutter, pictures, sheet: bool = False) -> None:
    """pictures(address) gives a picture's bytes, or None when the export does not hold it.

    sheet: the page is a spreadsheet export, whose table can have a title and a filter above the column names.
    """
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    page = _Page(cut, pictures, sheet)
    if title:
        text = _Page(Cutter(), pictures)
        text.feed(title[1])
        cut.title = " ".join("".join(text.out).split())
    cut.date = _last_modified(html)
    page.feed(html)
    page.close()
    page.flush()


def _last_modified(html: str) -> str:
    """The date in the line a Confluence export writes under a page's title."""
    line = re.search(r"class=[\"']page-metadata[\"'][^>]*>(.*?)</div>", html, re.I | re.S)
    words = " ".join(re.sub(r"<[^>]*>", " ", line[1]).split()) if line else ""
    when = re.search(r" on ([^()]*\d)\W*$", words)
    for shape in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(when[1] if when else "", shape).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def read_archive(data: bytes, cut: Cutter) -> None:
    """A web archive (MHTML): the page and its pictures as parts of one mail message."""
    message = email.message_from_bytes(data, policy=email.policy.default)
    page, found = None, {}
    for part in message.walk():
        body = part.get_payload(decode=True) or b""
        if part.get_content_type() == "text/html" and page is None:
            page = decode_html(body, part.get_content_charset() or "")
        elif kind(body):  # Confluence calls its pictures application/octet-stream
            for name in (part.get("Content-Location", ""), "cid:" + str(part.get("Content-ID", "")).strip("<> ")):
                if name and name != "cid:":
                    found[unquote(name)] = body
                    found[unquote(name).rsplit("/", 1)[-1]] = body
    if page is None:
        raise Problem("The web archive holds no page.")
    read(page, cut, lambda src: found.get(unquote(src)) or found.get(unquote(src).split("?")[0].rsplit("/", 1)[-1]))


def decode_html(data: bytes, charset: str = "") -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if not charset:
        named = re.search(rb"charset=[\"']?([\w-]+)", data[:4096], re.I)
        charset = named[1].decode() if named else "utf-8"
    try:
        return data.decode("utf-8-sig" if charset.lower() in ("utf-8", "utf8") else charset)
    except (LookupError, UnicodeDecodeError):
        return data.decode("cp1252", "replace")


def data_picture(src: str) -> bytes | None:
    head, _, body = src.partition(",")
    try:
        return base64.b64decode(unquote(body)) if ";base64" in head else unquote_to_bytes(body)
    except (binascii.Error, ValueError):
        return None


class _Page(HTMLParser):
    def __init__(self, cut: Cutter, pictures, sheet: bool = False):
        super().__init__(convert_charrefs=True)
        self.cut, self.pictures, self.sheet = cut, pictures, sheet
        self.out: list[str] = []
        self.skip: list[str] = []  # the open element whose content is not text, and those of its name inside it
        self.hidden: list[str] = []
        self.pre = 0
        self.struck = 0
        self.level = 0
        self.lists: list[list] = []  # [is numbered, next number]
        self.item = ""
        self.tables: list[_Table] = []
        self.waiting: list[tuple] = []  # pictures inside the paragraph being read

    # -- text

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        if not self.pre:
            data = re.sub(r"\s+", " ", data)
        if self.struck and data.strip():
            data = f"~~{data.strip()}~~ "
        self.out.append(data)

    def flush(self) -> None:
        text = "".join(self.out).replace("~~ ~~", " ")
        self.out = []
        if self.tables:
            table = self.tables[-1]
            if table.cell is not None:
                if text.strip():
                    table.cell.append(text)
                return
        waiting, self.waiting = self.waiting, []
        facts = {"number": self.item, "hidden": "yes" if self.hidden else ""}
        self.item = ""
        if self.level:
            self.cut.heading(self.level, text, **facts)
        else:
            self.cut.text(text, **facts)
        for picture in waiting:
            self.cut.picture(*picture)

    # -- elements

    def handle_starttag(self, tag: str, attrs) -> None:
        facts = {k: v or "" for k, v in attrs}
        if self.skip:
            if tag == self.skip[0] and tag not in _VOID:
                self.skip.append(tag)
            return
        if tag in _SKIP:
            if tag in ("iframe", "object", "svg"):
                self.cut.left_out(f"Parts of the page of the kind <{tag}>, which are not converted")
            self.skip.append(tag)
            return
        if self.hidden and tag == self.hidden[0] and tag not in _VOID:
            self.hidden.append(tag)
        elif not self.hidden and tag not in _VOID and ("hidden" in facts or re.search(r"display\s*:\s*none", facts.get("style", ""), re.I)):
            self.flush()
            self.hidden.append(tag)
        if tag == "br":
            self.out.append("\n" if self.pre or self.tables or self.out else "")
        elif tag == "img":
            self._picture(facts)
        elif tag == "table":
            self._open_table()
        elif tag in ("tr", "td", "th", "thead", "tbody", "tfoot") and self.tables:
            self._table_part(tag, facts)
        elif re.fullmatch(r"h[1-6]", tag):
            self.flush()
            self.level = 0 if self.tables else int(tag[1])
        elif tag == "pre":
            self.flush()
            self.pre += 1
        elif tag in ("s", "strike", "del"):
            self.struck += 1
        elif tag in _BLOCKS:
            self.flush()
            if tag in ("ul", "ol"):
                start = facts.get("start", "")
                self.lists.append([tag == "ol", int(start) if start.isdigit() else 1])
            elif tag == "li" and self.lists:
                if self.lists[-1][0]:
                    self.item = str(self.lists[-1][1])
                    self.lists[-1][1] += 1
                if "data-inline-task-id" in facts or "task-list-item" in facts.get("class", ""):
                    self.out.append("[x] " if "checked" in facts.get("class", "") else "[ ] ")
        elif tag == "input" and facts.get("type", "") == "checkbox":
            self.out.append("[x] " if "checked" in facts else "[ ] ")
        elif tag in ("video", "audio", "canvas"):
            self.cut.left_out(f"Parts of the page of the kind <{tag}>, which are not converted")

    def handle_endtag(self, tag: str) -> None:
        if self.skip:
            if tag == self.skip[0]:
                self.skip.pop()
            return
        if tag == "table" and self.tables:
            self._close_table()
        elif tag in ("td", "th", "tr") and self.tables:
            self._table_part("/" + tag, {})
        elif re.fullmatch(r"h[1-6]", tag):
            self.flush()
            self.level = 0
        elif tag == "pre":
            self.flush()
            self.pre = max(0, self.pre - 1)
        elif tag in ("s", "strike", "del"):
            self.struck = max(0, self.struck - 1)
        elif tag in _BLOCKS:
            self.flush()
            if tag in ("ul", "ol") and self.lists:
                self.lists.pop()
        if self.hidden and tag == self.hidden[0]:
            self.flush()
            self.hidden.pop()

    def _picture(self, facts: dict) -> None:
        src = facts.get("src", "") or facts.get("data-image-src", "")
        alt = facts.get("alt", "") or facts.get("title", "")
        if not src or (facts.get("width") in ("0", "1") and facts.get("height") in ("0", "1")):
            return
        if src.startswith("data:"):
            image, name = data_picture(src), "picture"
        else:
            image, name = self.pictures(src), unquote(src).split("?")[0].rsplit("/", 1)[-1]
        if image is None:
            self.cut.note(f"A picture is not in the export: {alt or name} ({src[:200]})")
            if alt and "emoticon" in facts.get("class", ""):
                self.out.append(alt)
        elif self.tables and self.tables[-1].row is not None:
            self.tables[-1].extras.setdefault(len(self.tables[-1].rows) - 1, []).append((image, name, alt))
        else:
            self.waiting.append((image, name, alt))

    # -- tables

    def _open_table(self) -> None:
        self.flush()
        self.tables.append(_Table())

    def _table_part(self, tag: str, facts: dict) -> None:
        table = self.tables[-1]
        if tag in ("td", "th", "/td", "/th", "tr", "/tr"):
            self.flush()
            table.close_cell()
        if tag == "tr":
            table.open_row()
        elif tag in ("td", "th"):
            table.open_cell(tag == "th", _span(facts.get("colspan")), _span(facts.get("rowspan")))

    def _close_table(self) -> None:
        self.flush()
        table = self.tables.pop()
        table.close_cell()
        rows = [r for r in table.rows]
        if self.tables and self.tables[-1].cell is not None:  # a table inside a cell belongs to that cell's text
            self.tables[-1].cell += [" | ".join(" ".join(c.split()) for c in row if c.strip()) for row in rows]
            for pictures in table.extras.values():
                self.tables[-1].extras.setdefault(len(self.tables[-1].rows) - 1, []).extend(pictures)
            return
        hidden = {"hidden": "yes"} if self.hidden else {}

        def after(i: int) -> None:
            for picture in table.extras.get(i, []):
                self.cut.picture(*picture)

        if rows and max(len(r) for r in rows) == 1:
            for i, row in enumerate(rows):
                self.cut.text("".join(row), **hidden)
                after(i)
            return
        header = True if table.named and len(rows) > 1 else None
        self.cut.table(rows, header, [dict(hidden) for _ in rows], after, self.sheet)


def _span(value: str | None) -> int:
    return min(max(int(value), 1), 1000) if value and value.isdigit() else 1


class _Table:
    def __init__(self):
        self.rows: list[list[str]] = []
        self.row: list[str] | None = None
        self.cell: list[str] | None = None
        self.named = False  # the first row is made of column names
        self.extras: dict[int, list] = {}
        self._down: dict[int, tuple[int, str]] = {}  # column → rows still covered from above, and the text
        self._shape = (True, 1, 1)
        self._names = 0

    def open_row(self) -> None:
        self.row = []
        self.rows.append(self.row)
        self._names = 0

    def _covered(self) -> None:
        while self.row is not None and len(self.row) in self._down:
            left, text = self._down.pop(len(self.row))
            if left > 1:
                self._down[len(self.row)] = (left - 1, text)
            self.row.append(text)

    def open_cell(self, name: bool, across: int, down: int) -> None:
        if self.row is None:
            self.open_row()
        self._covered()
        self.cell = []
        self._shape = (name, across, down)

    def close_cell(self) -> None:
        if self.cell is None or self.row is None:
            return
        text = "\n".join(t.strip() for t in self.cell if t.strip())
        name, across, down = self._shape
        self.cell = None
        if down > 1:
            self._down[len(self.row)] = (down - 1, text)
        self.row += [text] + [""] * (across - 1)
        self._covered()
        self._names += name
        if len(self.rows) == 1:
            self.named = self._names == sum(1 for c in self.row if c) and self._names > 1
