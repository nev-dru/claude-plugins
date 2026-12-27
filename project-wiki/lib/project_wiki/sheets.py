"""Excel files (.xlsx) and separated text (.csv, .tsv): one piece for each row, under the names of its columns."""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timedelta
from typing import NamedTuple

from .office import Package, attr, below, local, on
from .pieces import Cutter, run_together, struck

csv.field_size_limit(1 << 30)


def read_csv(text: str, cut: Cutter) -> None:
    text = text.replace("\r\n", "\n").replace("\r", "\n")  # Python's reader stops at the line ends of an old Mac export
    head = text[:65536]
    first = next((line for line in head.splitlines() if line.strip()), "")
    if re.fullmatch(r"sep=.", first):  # a line Excel writes to name the separator
        mark, text = first[-1], text.split("\n", 1)[-1]
    else:
        mark = _separator(head)
    rows = [row for row in csv.reader(io.StringIO(text), delimiter=mark)]
    cut.table(rows, sheet=True, rows_facts=[{"row": i} for i in range(1, len(rows) + 1)])


def _separator(head: str) -> str:
    """The mark that cuts the first lines into the most columns, the same number in each."""
    best, best_score = ",", 0.0
    for mark in ",;\t|":
        rows = [r for r in csv.reader(io.StringIO(head), delimiter=mark) if r][:20]
        widths = [len(r) for r in rows[:-1] or rows]  # the last row may be cut off
        if widths and max(widths) > 1:
            score = max(widths) * widths.count(max(widths)) / len(widths)
            if score > best_score:
                best, best_score = mark, score
    return best


def read_excel(data: bytes, cut: Cutter) -> None:
    package = Package(data)
    cut.title, cut.date = package.own_facts()
    main = package.part("officeDocument", "xl/workbook.xml")
    relations = package.relations(main)
    targets = {kind: target for kind, target in relations.values()}
    shared = [_parts(si) for si in _children(package.xml(targets.get("sharedStrings", "")), "si")]
    looks = _looks(package.xml(targets.get("styles", "")))
    book = package.xml(main)
    since_1904 = any(local(el.tag) == "workbookPr" and attr(el, "date1904") in ("1", "true") for el in (book if book is not None else ()))
    for sheet in (el for el in (book.iter() if book is not None else ()) if local(el.tag) == "sheet"):
        name = sheet.get("name", "")
        kind, target = relations.get(attr(sheet, "id"), ("", ""))
        cut.section(name)
        if kind != "worksheet":
            cut.note(f"The sheet {name!r} is a {'chart' if kind == 'chartsheet' else kind or 'missing part'}, which is not converted")
            continue
        _sheet(package, target, name, attr(sheet, "state") in ("hidden", "veryHidden"), shared, looks, since_1904, cut)


def _sheet(package: Package, part: str, name: str, hidden: bool, shared, looks: _Looks, since_1904: bool, cut: Cutter) -> None:
    root = package.xml(part)
    if root is None:
        return
    if hidden:
        cut.note(f"The sheet {name!r} is hidden in the file. Its rows are in the pieces, marked hidden.")
    cells: dict[int, dict[int, str]] = {}
    facts: dict[int, dict] = {}
    hidden_columns: list[str] = []
    row_number = 0
    relations = package.relations(part)
    for el in root.iter():
        tag = local(el.tag)
        if tag == "col" and attr(el, "hidden") in ("1", "true"):
            hidden_columns += [_letters(c) for c in range(int(el.get("min", 1)), min(int(el.get("max", 1)), int(el.get("min", 1)) + 50) + 1)]
        elif tag == "row":
            row_number = int(el.get("r") or row_number + 1)
            row = cells.setdefault(row_number, {})
            facts[row_number] = {"row": row_number, "hidden": "yes" if hidden or el.get("hidden") in ("1", "true") else ""}
            column = 0
            for c in el:
                column = _column_number(c.get("r", "")) or column + 1
                row[column] = _value(c, shared, looks, since_1904, cut)
                for formula in _children(c, "f"):
                    cut.links(re.findall(r'HYPERLINK\(\s*"([^"#][^"]*)"', formula.text or "", re.I), row[column])
        elif tag == "mergeCell":
            _fill(cells, el.get("ref", ""))
        elif tag == "hyperlink":
            at = re.match(r"([A-Z]+)(\d+)", el.get("ref", ""))
            text = cells.get(int(at[2]), {}).get(_column_number(at[1]), "") if at else ""
            cut.links([relations.get(attr(el, "id"), ("", ""))[1]], text)
        elif tag == "cfRule" and (el.get("dxfId", "") in looks.crossing or any(local(p.tag) == "strike" and on(p) for p in el.iter())):
            cut.note(f"The sheet {name!r} crosses out cells by a rule about their values. The pieces do not show which; look at the sheet.")
        elif tag in ("oddHeader", "evenHeader", "firstHeader", "oddFooter", "evenFooter", "firstFooter"):
            words = re.sub(r'&(?:"[^"]*"|K[0-9A-F]{6}|\d+|.)', " ", el.text or "", flags=re.S)
            if re.search(r"\w", re.sub(r"(?i)\b(?:page|of)\b", "", words)):
                cut.note(f"The page {tag[-6:].lower()} of the sheet {name!r} is not in the pieces. It says: {words}")
        elif tag == "oleObject":
            cut.note(f"The files placed in the sheet {name!r} are not converted.")
    if hidden_columns:
        cut.note(f"In the sheet {name!r} these columns are hidden in the file and are in the pieces: {', '.join(hidden_columns)}")
    comments = _comments(package, relations)
    width = max((c for row in cells.values() for c, v in row.items() if v), default=0)
    numbers = sorted(cells)
    rows = [[cells[n].get(c, "") for c in range(1, width + 1)] for n in numbers]

    def after(i: int) -> None:
        for cell, by, text in comments.pop(numbers[i], []):
            cut.text(text, kind="comment", by=by, row=numbers[i])

    cut.table(rows, sheet=True, rows_facts=[facts[n] for n in numbers], extras=after)
    for row, left in sorted(comments.items()):
        for cell, by, text in left:
            cut.text(text, kind="comment", by=by, row=row)
    for kind, target in relations.values():
        if kind == "drawing":
            _shapes(package.xml(target), cut)
            for found, picture in package.relations(target).values():
                if found == "image" and picture in package:
                    cut.picture(package.bytes(picture), picture.rsplit("/", 1)[-1])
                elif found in ("chart", "chartEx"):
                    cut.left_out("Charts, which are not converted; their numbers may stand in a sheet")
                elif found == "diagramData":
                    cut.left_out("SmartArt drawings, whose words are not in the pieces")


def _shapes(drawing, cut: Cutter) -> None:
    """The words in text boxes and shapes, which lie over the sheet and belong to no row."""
    for shape in below(drawing if drawing is not None else (), "sp"):
        if local(shape.tag) in ("sp", "cxnSp"):
            lines = []
            for line in (el for el in shape.iter() if local(el.tag) == "p"):
                words = []
                for run in line:
                    inside = list(below(run))
                    text = "\n" if local(run.tag) == "br" else "".join(t.text or "" for t in inside if local(t.tag) == "t")
                    crossed = {attr(p, "strike") for p in _children(run, "rPr")} - {"", "noStrike"}
                    words.append(struck(text) if crossed else text)
                    if any(local(el.tag) == "oMath" for el in inside):
                        cut.left_out("Formulas, kept as plain characters without their layout")
                lines.append(run_together("".join(words)))
            if "".join(lines).strip():
                cut.text("\n".join(lines))
            else:
                cut.left_out("Drawings made of shapes, which are not converted")


def _children(root, name: str):
    return [el for el in (root if root is not None else ()) if local(el.tag) == name]


def _parts(el) -> list[tuple[str, bool | None]]:
    """The differently formatted parts of a string, each with whether it is crossed out; None is: like the cell.

    The reading aids for Japanese are left out.
    """
    out = []
    for child in el:
        text, own = "", None
        if local(child.tag) == "t":
            text = child.text or ""
        elif local(child.tag) == "r":
            text = "".join(t.text or "" for t in _children(child, "t"))
            for looks in _children(child, "rPr"):
                own = any(on(mark) for mark in _children(looks, "strike"))
        out.append((re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m[1], 16)), text), own))
    return out


def _joined(parts: list[tuple[str, bool | None]], crossed: bool = False) -> str:
    return run_together("".join(struck(text) if (crossed if own is None else own) else text for text, own in parts))


_BUILT_IN = {**{n: "date" for n in (14, 15, 16, 17)}, **{n: "time" for n in (18, 19, 20, 21, 45, 46, 47)}, 22: "date time", 9: "percent", 10: "percent"}


class _Looks(NamedTuple):
    """What the look of a cell says about its content."""
    shapes: list[str]  # style number → "date", "time", "date time", "percent" or ""; a number does not say what it is
    crossed: list[bool]  # style number → whether the cell is crossed out
    crossing: set[str]  # the looks, by number, with which a rule can cross out cells


def _looks(root) -> _Looks:
    custom, shapes, crossed = {}, [], []

    def crosses(font) -> bool:
        return any(on(mark) for mark in _children(font, "strike"))

    fonts = [crosses(font) for el in _children(root, "fonts") for font in el]
    for el in root.iter() if root is not None else ():
        if local(el.tag) == "numFmt":
            code = re.sub(r'"[^"]*"|\\.|\[(?!h|m|s)[^\]]*\]|[_*].', "", el.get("formatCode", "").split(";")[0].lower())
            day, clock = bool(re.search(r"[dy]", code)), bool(re.search(r"[hs]", code))
            shape = " ".join(w for w, on in (("date", day), ("time", clock)) if on) or ("date" if re.search(r"m", code) else "")
            custom[el.get("numFmtId", "")] = shape or ("percent" if "%" in code else "")
    for el in _children(root, "cellXfs"):
        for xf in el:
            number, font = xf.get("numFmtId", "0"), int(xf.get("fontId", 0))
            shapes.append(custom.get(number, _BUILT_IN.get(int(number), "")))
            crossed.append(font < len(fonts) and fonts[font])
    rules = [any(crosses(font) for font in _children(look, "font")) for el in _children(root, "dxfs") for look in el]
    return _Looks(shapes, crossed, {str(i) for i, crossing in enumerate(rules) if crossing})


def _value(c, shared, looks: _Looks, since_1904: bool, cut: Cutter) -> str:
    style = int(c.get("s", 0))
    crossed = style < len(looks.crossed) and looks.crossed[style]
    index = next((v.text or "" for v in _children(c, "v")), "") if c.get("t") == "s" else ""
    parts = [_parts(el) for el in _children(c, "is")] + ([shared[int(index)]] if index and int(index) < len(shared) else [])
    if parts:
        return _joined(parts[0], crossed)
    text = _plain_value(c, looks.shapes[style] if style < len(looks.shapes) else "", since_1904, cut)
    return struck(text) if crossed else text


def _plain_value(c, shape: str, since_1904: bool, cut: Cutter) -> str:
    kind = c.get("t", "n")
    raw = ""
    formula = False
    for el in c:
        if local(el.tag) == "v":
            raw = el.text or ""
        elif local(el.tag) == "f":
            formula = True
    if not raw:
        if formula:
            cut.left_out("Cells with a formula whose result is not stored in the file; open and save it in Excel to store them")
        return ""
    if kind == "s":  # the number of a shared text that the file does not hold
        return ""
    if kind == "b":
        return "TRUE" if raw == "1" else "FALSE"
    if kind != "n":
        return raw
    number = float(raw)
    if shape == "percent":
        return f"{round(number * 100, 10):g}%"
    if shape and 0 <= number < 2958466:
        # Excel counts a 29 February 1900 that never was, so its day 60 and later are one too high.
        start = datetime(1904, 1, 1) if since_1904 else datetime(1899, 12, 30) if number >= 61 else datetime(1899, 12, 31)
        when = start + timedelta(seconds=round(number * 86400))
        if shape == "time":
            return when.strftime("%H:%M:%S") if number < 1 else f"{number * 24:g} hours"
        return when.strftime("%Y-%m-%d" if shape == "date" and not number % 1 else "%Y-%m-%d %H:%M")
    return str(int(number)) if number == int(number) and abs(number) < 1e15 else repr(number)


def _column_number(ref: str) -> int:
    number = 0
    for letter in re.match(r"[A-Z]*", ref.upper())[0]:
        number = number * 26 + ord(letter) - 64
    return number


def _letters(number: int) -> str:
    out = ""
    while number:
        number, rest = divmod(number - 1, 26)
        out = chr(65 + rest) + out
    return out


def _fill(cells: dict[int, dict[int, str]], ref: str) -> None:
    """Excel keeps a merged cell's text in its first cell only. Each row it covers needs it to be understood alone."""
    match = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", ref)
    if not match:
        return
    column, top, bottom = _column_number(match[1]), int(match[2]), int(match[4])
    text = cells.get(top, {}).get(column, "")
    for row in range(top + 1, bottom + 1):
        if text and any(cells.get(row, {}).values()):
            cells[row][column] = cells[row].get(column) or text


def _comments(package: Package, relations) -> dict[int, list[tuple[str, str, str]]]:
    """Row → its comments. New Excel writes a threaded comment twice; the old form then holds a notice, not the words."""
    out: dict[int, list[tuple[str, str, str]]] = {}
    threaded = {target for kind, target in relations.values() if kind == "threadedComment"}
    for kind, target in relations.values():
        root = package.xml(target) if kind == "comments" and not threaded or target in threaded else None
        authors = [a.text or "" for el in _children(root, "authors") for a in el]
        for el in root.iter() if root is not None else ():
            if local(el.tag) == "comment":
                by = authors[int(el.get("authorId", 0))] if int(el.get("authorId", 0)) < len(authors) else ""
                text = "".join(_joined(_parts(t)) for t in el if local(t.tag) == "text")
            elif local(el.tag) == "threadedComment":
                by, text = "", "".join(t.text or "" for t in el if local(t.tag) == "text")
            else:
                continue
            ref = el.get("ref", "")
            row = int(re.sub(r"\D", "", ref) or 0)
            out.setdefault(row, []).append((ref, by, text))
    return out
