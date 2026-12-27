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

from .pictures import kind
from .pieces import Cutter, run_together, struck
from .plain import read_text

_SILENT = {"script", "style", "head", "title"}  # what a browser does not show either
_SKIP = _SILENT | {"noscript", "template", "svg", "iframe", "object", "select", "button"}
_BLOCKS = {
    "p", "div", "li", "ul", "ol", "dl", "dt", "dd", "section", "article", "main", "header", "footer", "nav", "aside", "blockquote", "figure", "figcaption",
    "address", "details", "summary", "form", "fieldset", "hr", "body", "html", "caption",
}
# The end tag of these may be missing. What comes next then ends them.
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_ENDED_BY = {
    "p": _BLOCKS | _HEADINGS | {"table", "pre", "tr", "td", "th"}, "li": {"li"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"},
    "td": {"td", "th", "tr", "tbody", "tfoot"}, "th": {"td", "th", "tr", "tbody", "tfoot"}, "tr": {"tr", "tbody", "tfoot"},
}
_VOID = {"br", "img", "hr", "input", "meta", "link", "col", "wbr", "area", "base", "embed", "source", "track", "param"}


def read(html: str, cut: Cutter, pictures, sheet: bool = False) -> None:
    """pictures(address) gives a picture's bytes, or None when the export does not hold it.

    sheet: the page is a spreadsheet export, whose table can have a title and a filter above the column names.
    """
    page = _Page(cut, pictures, sheet)
    page.feed(html)
    page.close()
    page.flush()
    cut.links(page.links, "")
    cut.title, cut.date = " ".join(page.title.split()), _last_modified(html)


def _last_modified(html: str) -> str:
    """The date in the line a Confluence export writes under a page's title."""
    line = re.search(r"class=[\"']page-metadata[\"'][^>]{0,300}>(.{0,2000}?)</div>", html, re.I | re.S)
    words = " ".join(re.sub(r"<[^>]*>", " ", line[1]).split()) if line else ""
    when = re.search(r" on ([^()]*\d)\W*$", words)
    for shape in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(when[1] if when else "", shape).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def read_message(data: bytes, cut: Cutter) -> None:
    """A mail, or a web archive (MHTML), which is a page and its pictures as the parts of one mail."""
    message = email.message_from_bytes(data, policy=email.policy.default)
    page, texts, pictures, others = None, [], {}, {}  # pictures: name → number of the part; others: number → (name, bytes)
    for at, (part, is_twin) in enumerate(_leaves(message)):
        body, shape = part.get_payload(decode=True) or b"", part.get_content_type()
        name = part.get_filename() or ""
        if shape == "text/html" and page is None and not name:
            page = decode_html(body, part.get_content_charset() or "")
        elif shape == "text/plain" and not name:
            texts.append((decode_html(body, part.get_content_charset() or ""), is_twin))
        elif shape not in ("text/css", "text/javascript", "application/javascript"):
            address, own = unquote(str(part.get("Content-Location", ""))), str(part.get("Content-ID", "")).strip("<> ")
            others[at] = (name or address.rsplit("/", 1)[-1] or shape, body)
            if kind(body):  # Confluence calls its pictures application/octet-stream
                pictures.update({key: at for key in (address, address.rsplit("/", 1)[-1], own and f"cid:{own}") if key})
    head = [f"{name}: {message[name]}" for name in ("From", "To", "Cc", "Date", "Subject") if message[name]]
    is_mail = "@" in str(message["From"] or "")
    if is_mail:
        cut.text("\n".join(head), kind="properties")
    shown = set()

    def picture(src: str) -> bytes | None:
        src = unquote(src)
        at = pictures.get(src, pictures.get(src.split("?")[0].rsplit("/", 1)[-1]))
        shown.add(at)
        return others[at][1] if at is not None else None

    if page is not None:
        read(page, cut, picture)
    for text, is_twin in texts:
        if page is None or not is_twin:  # a mail often says the same twice, as a page and as text
            read_text(text, cut)
    if is_mail:
        when = message["Date"].datetime if message["Date"] else None
        cut.title, cut.date = str(message["Subject"] or ""), when.strftime("%Y-%m-%d") if when else ""
    left = [name for at, (name, _) in others.items() if at not in shown]
    if left:
        cut.note(f"These files in it are not converted. Save each on its own and add it: {', '.join(left)}")


def _leaves(message, is_twin: bool = False):
    """The parts that hold something, each with whether it says the same as the one beside it. A forwarded mail is one part."""
    if message.get_content_maintype() != "multipart" or not message.is_multipart():  # a damaged one names parts and has none
        yield message, is_twin
        return
    for part in message.iter_parts():
        yield from _leaves(part, message.get_content_subtype() == "alternative")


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


_CROSSES = re.compile(r"text-decoration(?:-line)?\s*:[^;{}]{0,200}line-through", re.I)


class _Page(HTMLParser):
    def __init__(self, cut: Cutter, pictures, sheet: bool = False):
        super().__init__(convert_charrefs=True)
        self.cut, self.pictures, self.sheet = cut, pictures, sheet
        self.out: list[str] = []
        self.skip: list[str] = []  # the open element whose content is not text, and those of its name inside it
        self.within = ""  # the innermost of those: the title and the style rules are read all the same
        self.title = self.rules = ""
        self.crossing: set[tuple[str, str]] = set()  # (element or "", class) that a style rule crosses out
        self.links: list[str] = []  # the addresses in the text being read
        self.open: list[tuple[str, bool, bool]] = []  # each open element, whether it crosses out, whether it hides
        self.crossed = self.hidden = 0  # how many of the open ones do
        self.pre = 0
        self.level = 0
        self.lists: list[list] = []  # [is numbered, next number]
        self.item = ""
        self.tables: list[_Table] = []
        self.waiting: list[tuple] = []  # pictures inside the paragraph being read

    # -- text

    def handle_data(self, data: str) -> None:
        if self.skip:
            if self.skip[0] in _SILENT:
                self.title += data if self.within == "title" else ""
                self.rules += data if self.within == "style" else ""
            return
        if not self.pre:
            data = re.sub(r"\s+", " ", data)
        if self.crossed and data.strip():
            data = f"{struck(data.strip())} "
        self.out.append(data)

    def flush(self) -> None:
        text = run_together("".join(self.out))
        self.out = []
        if text.strip():
            self.cut.links(self.links, text)
            self.links = []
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
        if tag == "body" and self.skip[:1] == ["head"]:  # </head> may be missing
            self.skip = []
        if self.skip:
            self.within = tag
            if tag == self.skip[0] and tag not in _VOID:
                self.skip.append(tag)
            return
        if tag in _SKIP:
            if tag not in _SILENT:
                self.cut.left_out(f"Parts of the page of the kind <{tag}>, which are not converted")
            self.within = tag
            self.skip.append(tag)
            return
        while self.open and tag in _ENDED_BY.get(self.open[-1][0], ()):
            self._end()
        if tag not in _VOID:
            self._begin(tag, facts)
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
        elif tag == "a":
            self.links += [facts["href"]] if facts.get("href") and not re.match(r"#|javascript:", facts["href"], re.I) else []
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
        elif tag == "input" and facts.get("type", "").lower() in ("checkbox", "radio"):
            self.out.append("[x] " if "checked" in facts else "[ ] ")
        elif tag == "input" and facts.get("value") and facts.get("type", "").lower() not in ("hidden", "submit", "button", "reset", "image"):
            self.cut.left_out("Fields of a form with something typed in, which is not in the pieces")
        elif tag in ("video", "audio", "canvas", "embed"):
            self.cut.left_out(f"Parts of the page of the kind <{tag}>, which are not converted")

    def handle_endtag(self, tag: str) -> None:
        if self.skip:
            if tag == "style":
                self._read_rules()
            self.within = ""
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
        elif tag in _BLOCKS:
            self.flush()
            if tag in ("ul", "ol") and self.lists:
                self.lists.pop()
        for at in range(len(self.open) - 1, max(-1, len(self.open) - 513), -1):  # browsers nest 512 deep at most
            if self.open[at][0] == tag:
                while len(self.open) > at:
                    self._end()
                break
            if self.open[at][0] in ("td", "th") and tag not in ("tr", "tbody", "thead", "tfoot", "table"):
                break  # an end tag in a cell ends nothing outside it

    def _begin(self, tag: str, facts: dict) -> None:
        crosses = tag in ("s", "strike", "del") or bool(_CROSSES.search(facts.get("style", ""))) or any(
            (name, one) in self.crossing for one in facts.get("class", "").split() for name in ("", tag))
        hides = "hidden" in facts or bool(re.search(r"display\s*:\s*none", facts.get("style", ""), re.I))
        if hides and not self.hidden:
            self.flush()
        self.open.append((tag, crosses, hides))
        self.crossed += crosses
        self.hidden += hides

    def _end(self) -> None:
        _, crosses, hides = self.open.pop()
        if hides and self.hidden == 1:
            self.flush()
        self.crossed -= crosses
        self.hidden -= hides

    def _read_rules(self) -> None:
        """Which classes the page's own style rules cross out. Google Docs and Excel write such rules when they save a page."""
        rules, self.rules = "".join(part.split("*/", 1)[-1] for part in self.rules.split("/*")), ""
        for rule in rules.split("}"):
            names, _, says = rule.rpartition("{")
            for name in names.split("{")[-1].split(",") if _CROSSES.search(says) else ():
                simple = re.fullmatch(r"(\w*)\.([\w-]+)", name.strip())
                if simple:
                    self.crossing.add((simple[1].lower(), simple[2]))
                elif name.strip().lower() not in ("s", "strike", "del"):
                    self.cut.note(f"A style rule of the page crosses out text, and the pieces do not show where; look at the page: {name.strip()}")

    def _picture(self, facts: dict) -> None:
        src = facts.get("src", "") or facts.get("data-image-src", "")
        alt = facts.get("alt", "") or facts.get("title", "")
        if not src or (facts.get("width") in ("0", "1") and facts.get("height") in ("0", "1")):
            return
        if src.startswith("data:"):
            image, name = data_picture(src), "picture"
        else:
            image, name = self.pictures(src), unquote(src).split("?")[0].rsplit("/", 1)[-1]
        if "emoticon" in facts.get("class", ""):  # with its picture or without: the sentence must read the same when that is added later
            self.handle_data(alt)
        if image is None:
            self.cut.note(f"A picture is not in the export: {alt or name} ({src[:200]})")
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
        rows = table.rows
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
        # With its row a piece is known as one of a sheet, and the columns that an export fills in anew do not count as a change.
        self.cut.table(rows, header, [{"row": i if self.sheet else "", **hidden} for i in range(1, len(rows) + 1)], after, self.sheet)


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
