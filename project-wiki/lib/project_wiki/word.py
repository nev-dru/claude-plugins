"""Word files (.docx): paragraphs, numbered lists, tables, footnotes, comments and pictures, in reading order."""
from __future__ import annotations

import re
from typing import NamedTuple

from .office import Package, attr, below, first_choice, local, on
from .pieces import Cutter, run_together, struck


def read(data: bytes, cut: Cutter) -> None:
    _Word(Package(data), cut).read()


class _Style(NamedTuple):
    """What a style says itself. None is what it leaves to the style it is based on."""
    name: str = ""
    level: int | None = None
    listed: tuple | None = None
    strike: bool | None = None
    dstrike: bool | None = None
    vanish: bool | None = None


class _Word:
    def __init__(self, package: Package, cut: Cutter):
        self.package, self.cut = package, cut
        self.main = package.part("officeDocument", "word/document.xml")
        self.relations = package.relations(self.main)
        self.styles = self._styles()
        self.numbers = _Numbers(self._part("numbering"))
        self.footnotes = self._notes("footnotes", "footnote")
        self.endnotes = self._notes("endnotes", "endnote")
        self.comments = self._notes("comments", "comment")

    def _part(self, kind: str):
        for found, target in self.relations.values():
            if found == kind:
                return self.package.xml(target)
        return None

    def _styles(self) -> dict[str, _Style]:
        """Style id → the style, with what it takes over from the styles it is based on."""
        raw = {}
        root = self._part("styles")
        for style in root if root is not None else ():
            if local(style.tag) != "style":
                continue
            based, says = "", {}
            for el in style.iter():
                tag = local(el.tag)
                if tag == "name":
                    says["name"] = attr(el, "val").lower()  # the English name, whatever language the ids are in
                elif tag == "basedOn":
                    based = attr(el, "val")
                elif tag == "outlineLvl":
                    says["level"] = int(attr(el, "val") or 9)
                elif tag == "numPr":
                    says["listed"] = _list_of(el)
                elif tag in ("strike", "dstrike", "vanish"):
                    says[tag] = on(el)
            raw[attr(style, "styleId")] = (based, _Style(**says))
        out = {}
        for style_id, (based, style) in raw.items():
            seen = {style_id}
            while based in raw and based not in seen:
                seen.add(based)
                based, parent = raw[based]
                style = _Style(*(theirs if own is None else own for own, theirs in zip(style, parent)))
            out[style_id] = style
        return out

    def _notes(self, kind: str, tag: str) -> dict[str, tuple[str, str]]:
        """Footnotes, endnotes or comments: id → (who wrote it, its text)."""
        root = self._part(kind)
        out = {}
        for el in root if root is not None else ():
            if local(el.tag) == tag and attr(el, "type") not in ("separator", "continuationSeparator", "continuationNotice"):
                text = "\n".join(filter(None, (_Paragraph(self, p).text for p in el.iter() if local(p.tag) == "p")))
                out[attr(el, "id")] = (attr(el, "author"), text)
        return out

    def read(self) -> None:
        self.cut.title, self.cut.date = self.package.own_facts()
        root = self.package.xml(self.main)
        for body in root if root is not None else ():
            if local(body.tag) == "body":
                self._blocks(body)
        for kind, target in self.relations.values():
            if kind in ("header", "footer"):
                part = self.package.xml(target)
                for p in part.iter() if part is not None else ():
                    if local(p.tag) == "p":
                        text = _Paragraph(self, p).text.strip()
                        if text:
                            self.cut.note(f"The page {kind} is not in the pieces. It says: {text}")
                if part is not None and any(local(el.tag) in ("blip", "imagedata") for el in below(part)):
                    self.cut.left_out(f"Page {kind}s with a picture, which is not in the pieces")

    def _blocks(self, parent) -> None:
        for el in parent:
            tag = local(el.tag)
            if tag == "p":
                self._paragraph(el)
            elif tag == "tbl":
                self._table(el)
            elif tag == "AlternateContent":
                self._blocks(first_choice(el))
            elif tag in ("sdt", "sdtContent", "customXml", "ins", "moveTo", "smartTag"):
                self._blocks(el)
            elif tag in ("del", "moveFrom"):
                self.cut.left_out("Paragraphs or tables marked as deleted, left out of the pieces")
            elif tag == "altChunk":
                self.cut.left_out("Whole documents placed inside this one, which are not converted")

    def _paragraph(self, el, **facts) -> None:
        p = _Paragraph(self, el)
        name, level = p.style.name, p.style.level
        if name.startswith("toc ") and name != "toc heading":
            self.cut.left_out("Lines of the table of contents, left out because the headings repeat them")
            return
        level = level if p.level is None else p.level
        number = self._number(p)
        if name == "title":
            self.cut.heading(1, p.text, number=number, **facts)
        elif level is not None and level < 9:
            self.cut.heading(level + 1, p.text, number=number, **facts)
        else:
            self.cut.text(p.text, number=number, **facts)
        self._extras(p)

    def _number(self, p: _Paragraph) -> str:
        """The number Word shows before the paragraph. An empty one counts too, so ask for each in its turn."""
        return self.numbers.next(p.listed or p.style.listed)

    def _in_cell(self, p: _Paragraph) -> str:
        """A row is one piece, so the numbers in its cells can only stand in its text. Often one is the requirement's ID."""
        return f"{self._number(p)} {p.text}".strip()

    def _extras(self, p: _Paragraph) -> None:
        """What stands in a paragraph besides its text, each as a piece after it."""
        for text in p.hidden:
            self.cut.text(text, hidden="yes")
        for box in p.boxes:
            self._blocks(box)
        for relation, alt in p.pictures:
            kind, target = self.relations.get(relation, ("", ""))
            if target in self.package:
                self.cut.picture(self.package.bytes(target), target.rsplit("/", 1)[-1], alt)
            else:
                self.cut.note(f"A picture is only linked, not in the file: {target or alt or 'no name'}")
        for ref in p.footnotes:
            self.cut.text(self.footnotes.get(ref, ("", ""))[1], kind="footnote")
        for ref in p.endnotes:
            self.cut.text(self.endnotes.get(ref, ("", ""))[1], kind="endnote")
        for ref in p.comments:
            by, text = self.comments.get(ref, ("", ""))
            self.cut.text(text, kind="comment", by=by)

    def _table(self, table) -> None:
        rows: list[list[str]] = []
        extras: list[list[_Paragraph]] = []
        header = None
        open_cells: dict[int, str] = {}  # column → text of a cell that spans rows downwards
        for tr in _rows(table):
            row: list[str] = []
            found: list[_Paragraph] = []
            if not rows and any(local(e.tag) == "tblHeader" and attr(e, "val") not in ("0", "false") for e in tr.iter()):
                header = True
            for tc in _cells(tr):
                span, merged = 1, None
                for el in tc:
                    if local(el.tag) == "tcPr":
                        for prop in el:
                            if local(prop.tag) == "gridSpan":
                                span = int(attr(prop, "val") or 1)
                            elif local(prop.tag) == "vMerge":
                                merged = attr(prop, "val") or "continue"
                paragraphs = [_Paragraph(self, p) for p in _paragraphs(tc)]
                if merged == "continue" and not any(p.text.strip() for p in paragraphs):  # Word shows no number in it either
                    text = open_cells.get(len(row), "")
                else:
                    text = "\n".join(filter(None, map(self._in_cell, paragraphs)))
                if not merged:
                    open_cells.pop(len(row), None)
                elif merged != "continue":
                    open_cells[len(row)] = text
                found += paragraphs
                row += [text] + [""] * (span - 1)
            rows.append(row)
            extras.append(found)
        if rows and all(len(r) == 1 for r in rows):  # a box around text, not a table
            for row, found in zip(rows, extras):
                self.cut.text(row[0])
                for p in found:
                    self._extras(p)
            return
        self.cut.table(rows, header, extras=lambda i: [self._extras(p) for p in extras[i]])


def _rows(table):
    for el in table:
        if local(el.tag) == "tr":
            yield el
        elif local(el.tag) in ("sdt", "sdtContent", "customXml"):
            yield from _rows(el)


def _cells(row):
    for el in row:
        if local(el.tag) == "tc":
            yield el
        elif local(el.tag) in ("sdt", "sdtContent", "customXml"):
            yield from _cells(el)


def _paragraphs(parent):
    """The paragraphs of a cell, those of a table inside it included, without those of text boxes."""
    for el in parent:
        if local(el.tag) == "p":
            yield el
        elif local(el.tag) in ("sdt", "sdtContent", "customXml", "ins", "tbl", "tr", "tc"):
            yield from _paragraphs(el)


def _list_of(num_pr) -> tuple[str, int] | None:
    num, level = "", 0
    for el in num_pr:
        if local(el.tag) == "numId":
            num = attr(el, "val")
        elif local(el.tag) == "ilvl":
            level = int(attr(el, "val") or 0)
    return (num, level) if num else None


class _Paragraph:
    """One paragraph's text, and what else stands in it."""

    def __init__(self, word: _Word, el):
        self.word = word
        self.style, self.level, self.listed = _Style(), None, None
        self.hidden: list[str] = []
        self.boxes: list = []
        self.pictures: list[tuple[str, str]] = []
        self.footnotes: list[str] = []
        self.endnotes: list[str] = []
        self.comments: list[str] = []
        self.addresses: list[str] = []
        self._out: list[str] = []
        for child in el:
            if local(child.tag) == "pPr":
                for prop in child:
                    tag = local(prop.tag)
                    if tag == "pStyle":
                        self.style = word.styles.get(attr(prop, "val"), self.style)
                    elif tag == "outlineLvl":
                        self.level = int(attr(prop, "val") or 9)
                    elif tag == "numPr":
                        self.listed = _list_of(prop)
            else:
                self._inline(child)
        self.text = run_together("".join(self._out))
        word.cut.links(self.addresses, self.text)

    def _inline(self, el) -> None:
        tag, cut = local(el.tag), self.word.cut
        if tag == "hyperlink":
            self.addresses.append(self.word.relations.get(attr(el, "id"), ("", ""))[1])
        elif tag == "fldSimple":
            self._field(attr(el, "instr"))
        if tag == "r":
            self._run(el)
        elif tag in ("del", "moveFrom"):
            cut.left_out("Passages marked as deleted, left out of the pieces")
        elif tag == "commentReference":
            self.comments.append(attr(el, "id"))
        elif tag in ("oMath", "oMathPara"):
            self._out.append("".join(t.text or "" for t in el.iter() if local(t.tag) == "t"))
            cut.left_out("Formulas, kept as plain characters without their layout")
        elif tag == "AlternateContent":
            for child in first_choice(el):
                self._inline(child)
        elif tag not in ("pPr", "rPr", "sdtPr", "proofErr", "bookmarkStart", "bookmarkEnd"):
            for child in el:
                self._inline(child)

    def _field(self, code: str) -> None:
        address = re.match(r'\s*HYPERLINK\s+"([^"]+)"', code)
        self.addresses += address.groups() if address else ()

    def _run(self, run) -> None:
        style, own = _Style(), {}
        for el in run:
            if local(el.tag) == "rPr":
                for prop in el:
                    if local(prop.tag) == "rStyle":
                        style = self.word.styles.get(attr(prop, "val"), style)
                    elif local(prop.tag) in ("strike", "dstrike", "vanish"):
                        own[local(prop.tag)] = on(prop)
        # Word lets a mark of the run's style take away the same mark of the paragraph's style.
        crossed, twice, hidden = (own.get(mark, bool(getattr(self.style, mark)) != bool(getattr(style, mark))) for mark in ("strike", "dstrike", "vanish"))
        text: list[str] = []
        for el in run:
            self._in_run(el, text)
        words = "".join(text)
        if hidden and words.strip():
            self.hidden.append(words)
        else:
            self._out.append(struck(words) if crossed or twice else words)

    def _in_run(self, el, text: list[str]) -> None:
        tag, cut = local(el.tag), self.word.cut
        if tag == "t":
            text.append(el.text or "")
        elif tag == "tab":
            text.append(" ")
        elif tag in ("br", "cr"):
            text.append("\n")
        elif tag == "instrText":
            self._field(el.text or "")
        elif tag == "noBreakHyphen":
            text.append("-")
        elif tag == "sym":
            cut.left_out("Characters from a symbol font, which have no letter to keep")
        elif tag == "footnoteReference":
            self.footnotes.append(attr(el, "id"))
        elif tag == "endnoteReference":
            self.endnotes.append(attr(el, "id"))
        elif tag == "commentReference":
            self.comments.append(attr(el, "id"))
        elif tag == "AlternateContent":
            for child in first_choice(el):
                self._in_run(child, text)
        elif tag in ("drawing", "pict", "object"):
            self._drawing(el)

    def _drawing(self, drawing) -> None:
        alt, found = "", False
        cut = self.word.cut
        for el in below(drawing, "txbxContent"):  # a box's content is read as paragraphs of their own
            tag = local(el.tag)
            if tag == "docPr":
                alt = attr(el, "descr") or attr(el, "title")
            elif tag == "txbxContent":
                self.boxes.append(el)
                found = True
            elif tag in ("blip", "imagedata"):
                relation = attr(el, "embed") or attr(el, "link") or attr(el, "id")
                if relation:
                    self.pictures.append((relation, alt or attr(el, "title")))
                    found = True
            elif tag == "chart":
                cut.left_out("Charts, whose numbers are not in the pieces")
                found = True
            elif tag == "relIds":
                cut.left_out("SmartArt drawings, whose words are not in the pieces")
                found = True
            elif tag == "OLEObject":
                cut.left_out("Files placed inside this one, which are not converted")
                found = True
        if not found:
            cut.left_out("Drawings made of shapes, which are not converted")


class _Numbers:
    """The numbers Word shows in front of headings and list items. The file holds only the rules that make them."""

    def __init__(self, root):
        self.levels: dict[str, dict[int, tuple[int, str, str]]] = {}  # abstract list → level → (start, format, pattern)
        self.lists: dict[str, str] = {}
        self.starts: dict[tuple[str, int], int] = {}
        self.counts: dict[str, dict[int, int]] = {}
        self.begun: set[tuple[str, int]] = set()
        for el in root if root is not None else ():
            if local(el.tag) == "abstractNum":
                self.levels[attr(el, "abstractNumId")] = dict(self._level(lvl) for lvl in el if local(lvl.tag) == "lvl")
            elif local(el.tag) == "num":
                num = attr(el, "numId")
                for child in el:
                    if local(child.tag) == "abstractNumId":
                        self.lists[num] = attr(child, "val")
                    elif local(child.tag) == "lvlOverride":
                        for change in child:
                            if local(change.tag) == "startOverride":
                                self.starts[num, int(attr(child, "ilvl") or 0)] = int(attr(change, "val") or 1)

    @staticmethod
    def _level(lvl) -> tuple[int, tuple[int, str, str]]:
        start, shape, pattern = 1, "decimal", ""
        for el in lvl:
            if local(el.tag) == "start":
                start = int(attr(el, "val") or 1)
            elif local(el.tag) == "numFmt":
                shape = attr(el, "val")
            elif local(el.tag) == "lvlText":
                pattern = attr(el, "val")
        return int(attr(lvl, "ilvl") or 0), (start, shape, pattern)

    def next(self, listed: tuple[str, int] | None) -> str:
        if not listed or listed[0] not in self.lists:
            return ""
        num, level = listed
        abstract = self.lists[num]
        levels = self.levels.get(abstract, {})
        if level not in levels:
            return ""
        counts = self.counts.setdefault(abstract, {})  # lists that share their rules also share their count
        start, shape, pattern = levels[level]
        if (num, level) in self.starts and (num, level) not in self.begun:
            self.begun.add((num, level))
            counts[level] = self.starts[num, level]
        else:
            counts[level] = counts[level] + 1 if level in counts else start
        for deeper in [d for d in counts if d > level]:
            del counts[deeper]
        if shape in ("bullet", "none"):
            return ""
        for i in range(level + 1):
            first, form, _ = levels.get(i, (1, "decimal", ""))
            pattern = pattern.replace(f"%{i + 1}", _count(counts.setdefault(i, first), form))
        return pattern.strip()


def _count(n: int, shape: str) -> str:
    if shape in ("lowerLetter", "upperLetter"):
        text = chr(97 + (n - 1) % 26) * ((n - 1) // 26 + 1)
        return text.upper() if shape == "upperLetter" else text
    if shape in ("lowerRoman", "upperRoman"):
        text = ""
        for value, sign in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
            text += sign * (n // value)
            n %= value
        return text.upper() if shape == "upperRoman" else text
    return f"{n:02d}" if shape == "decimalZero" else str(n)
