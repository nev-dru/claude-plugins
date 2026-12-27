"""PDF files. pypdf reads them, in a process of its own that is stopped when it takes too long or too much memory.

A PDF holds letters and where they stand, not paragraphs. The headings come from the file's bookmarks, or from the
size of the letters when it has none. The paragraphs and table rows come from the gaps between lines and words.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
import unicodedata
from collections import Counter
from pathlib import Path

from . import Problem
from .pieces import OWN_ID, Cutter

SECONDS = 600
MEGABYTES = 2048
_VENDOR = Path(__file__).resolve().parent.parent / "vendor"


class _Line:
    def __init__(self, y: float, size: float, cells: list):
        self.y, self.size = y, size
        self.cells = [(left, right, _letters_apart(text).strip()) for left, right, text in cells]
        self.left, self.right = self.cells[0][0], self.cells[-1][1]

    @property
    def text(self) -> str:
        return " | ".join(text for _, _, text in self.cells)

    @property
    def first_word(self) -> float:
        """The width of the first word with the space before it."""
        left, right, text = self.cells[0]
        return (right - left) * (len(text.split()[0]) + 1) / len(text)


def read(path: Path, cut: Cutter) -> None:
    if sys.version_info < (3, 11):
        raise Problem(
            f"Reading a PDF needs Python 3.11 or later, and this is {sys.version_info[0]}.{sys.version_info[1]}. Install a newer one "
            "(for example: brew install python3, or uv python install 3.13) and add the file again. The other formats work as they are."
        )
    found = _in_own_process(path)
    cut.title, cut.date = found["title"], found["date"]
    pages = found["pages"]
    for page in pages:
        page["lines"] = [_Line(*line) for line in page["lines"]]
        page["empty"] = not page["lines"]
        cut.links(page["links"], " ".join(line.text for line in page["lines"]))
    _without_page_furniture(pages, cut)
    look = _Look([page["lines"] for page in pages], [(t["level"], _plain(t["title"]), t["page"]) for t in found["bookmarks"]])
    if look.sizes and not found["bookmarks"]:
        cut.note("The PDF has no bookmarks, so the headings are the lines in larger letters. Headings in the size of the text are plain pieces.")
    rows = 0
    for number, page in enumerate(pages, 1):
        for kind, level, text in _blocks(page["lines"], number, look):
            if kind == "heading":
                cut.heading(level, text, page=number)
                continue
            rows += kind == "row"
            before = cut.pieces[-1] if cut.pieces else None
            # A sentence that runs over the end of a page is one piece, under the page where it starts.
            if (kind == "text" and before and before.get("page") == str(number - 1) and not before.get("kind")
                    and re.search(r"[\w,;]$", before.text) and re.match(r"[a-z(]", text)):
                before.text = f"{before.text} {text}"
            else:
                cut.text(text, page=number)
        for picture in page["pictures"]:
            cut.picture(None, path.name, "A picture in the PDF", page=number, fingerprint=picture)
        if page["empty"]:
            if not page["pictures"]:
                cut.picture(None, path.name, "A page without text that a program can read", page=number, fingerprint=page["mark"])
            cut.note(f"Page {number} has no text that a program can read. Look at it as a picture.")
        for trouble in page["trouble"]:
            cut.note(f"Page {number}: {trouble}")
    for kind, words in (
        ("crossed", "Words are crossed out by a mark laid over the page, and the pieces show them as if they still held. Look at the pages"),
        ("comments", "Comments, highlights or stamps laid over the page are not in the pieces. Look at the pages"),
        ("fields", "What was typed into the fields of a form is not in the pieces. Look at the pages"),
    ):
        on = [str(number) for number, page in enumerate(pages, 1) if kind in page["over"]]
        if on:
            cut.note(f"{words}: {', '.join(on)}")
    if found["attached"]:
        cut.note(f"Files attached to the PDF are not converted. Save each on its own and add it: {', '.join(found['attached'])}")
    if rows:
        cut.note(f"{rows} lines look like rows of a table. A PDF does not hold tables, so each line is one piece, and a row whose cells have several lines may be cut up.")
    if any(page["drawn"] for page in pages):
        cut.note(f"Pages with drawn lines or shapes, which may be a diagram; look at them: {', '.join(str(n) for n, p in enumerate(pages, 1) if p['drawn'])}")


class _Look:
    """What the whole document looks like: the size and the line distance of its text, and what its headings are."""

    def __init__(self, pages: list[list[_Line]], bookmarks: list[tuple[int, str, int]]):
        self.bookmarks = {(page, title): level for level, title, page in bookmarks}
        letters: Counter = Counter()
        for page in pages:
            for line in page:
                letters[round(line.size, 1)] += len(line.text)
        self.body = letters.most_common(1)[0][0] if letters else 1.0
        larger = sorted({size for size in letters if size > self.body * 1.12}, reverse=True)
        self.sizes = {} if bookmarks else {size: min(level, 6) for level, size in enumerate(larger, 1)}
        gaps = Counter(
            round((b.y - a.y) / b.size, 1)
            for page in pages for a, b in zip(page, page[1:])
            if len(a.cells) == len(b.cells) == 1 and abs(a.size - b.size) < 0.5 and 0.8 <= (b.y - a.y) / b.size <= 1.6
        )
        # The most usual distance is the one between lines of a paragraph, unless each paragraph is one line.
        usual = [gap for gap, count in gaps.items() if count >= max(gaps.values()) / 3]
        self.pitch = min(usual) if usual else 1.2

    def level(self, text: str, page: int, size: float) -> int:
        """The heading level of this line, or 0."""
        plain = _plain(text)
        if self.bookmarks:
            return next((self.bookmarks[at, plain] for at in (page, page - 1) if (at, plain) in self.bookmarks), 0)
        return self.sizes.get(round(size, 1), 0) if len(text) <= 200 and re.search(r"\w", text) else 0


_ITEM = re.compile(rf"(?:[•‣◦▪●○\uf0b7]\s*|[–*-]\s+|\(?\d{{1,3}}\)\s*|\d{{1,3}}\.\s+|\(?[a-z]\)\s*|[a-z]\.\s+)\S|[\[(]?{OWN_ID}[\])]?(?:[:.]|\s)")


def _blocks(lines: list[_Line], page: int, look: _Look) -> list[tuple[str, int, str]]:
    out: list[tuple[str, int, str]] = []
    prose = [line.right for line in lines if len(line.cells) == 1]
    edge = max(prose, default=0)
    block: list[_Line] = []
    row: list[_Line] = []  # the lines of the table row being read; the first holds its cells

    def flush() -> None:
        if block:
            out.append(("text", 0, _join([line.text for line in block])))
            block.clear()
        if row:
            out.append(("row", 0, " | ".join(text for _, _, text in row[0].cells)))
            row.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        after = lines[i + 1] if i + 1 < len(lines) else None
        level = look.level(line.text.replace(" | ", " "), page, line.size)
        if level:
            flush()
            out.append(("heading", level, line.text.replace(" | ", " ")))
        elif after and look.bookmarks and look.level(f"{line.text} {after.text}", page, line.size):  # a heading broken over two lines
            flush()
            out.append(("heading", look.level(f"{line.text} {after.text}", page, line.size), f"{line.text} {after.text}"))
            i += 1
        elif len(line.cells) > 1:
            flush()
            row.append(line)
        elif row and (cell := _continues(row, line, look)):
            left, right, text = row[0].cells[cell]
            row[0].cells[cell] = (left, right, _join([text, line.text]))
            row.append(line)
        else:
            if row or (block and _new_paragraph(block[-1], line, edge, look)):
                flush()
            block.append(line)
        i += 1
    flush()
    joined: list[tuple[str, int, str]] = []
    for block_kind, level, text in out:  # a heading in large letters that takes two lines
        if joined and block_kind == "heading" == joined[-1][0] and level == joined[-1][1] and not look.bookmarks and text[:1].islower():
            joined[-1] = ("heading", level, f"{joined[-1][2]} {text}")
        else:
            joined.append((block_kind, level, re.sub(r"^[•‣◦▪●○\uf0b7]\s*", "", text)))
    return joined


def _continues(row: list[_Line], line: _Line, look: _Look) -> int:
    """The cell of the row, after its first, that this line goes on with, or 0."""
    if line.y - row[-1].y > look.pitch * 1.15 * line.size:
        return 0
    return next((i for i, (left, _, _) in enumerate(row[0].cells) if i and abs(left - line.left) < 0.3 * line.size), 0)


def _new_paragraph(before: _Line, line: _Line, edge: float, look: _Look) -> bool:
    if _ITEM.match(line.text) or abs(line.size - before.size) > 0.1 * before.size:
        return True
    if line.y - before.y > look.pitch * 1.2 * line.size or line.y < before.y:
        return True
    # A program that breaks lines puts each word on the line where it still fits.
    return before.right + line.first_word < edge - line.size


def _join(lines: list[str]) -> str:
    text = lines[0]
    for line in lines[1:]:
        text = text + line if re.search(r"\w-$", text) and re.match(r"[a-z]", line) else f"{text} {line}"
    return text


def _plain(text: str) -> str:
    """For comparing a heading with its bookmark: the space after a heading's number is often only a gap."""
    return "".join(_letters_apart(text).split()).casefold()


def _letters_apart(text: str) -> str:
    """A PDF stores the drawn sign "ﬁ" where the document says "fi", and a search for "first" would miss it."""
    return re.sub("[\ufb00-\ufb06]", lambda sign: unicodedata.normalize("NFKC", sign[0]), text)


def _without_page_furniture(pages: list[dict], cut: Cutter) -> None:
    """Take out the header and footer that stand on most pages, and say what they were."""
    def edges(lines: list[_Line]) -> list[_Line]:
        return lines if len(lines) <= 4 else lines[:2] + lines[-2:]

    def shape(line: _Line) -> str:
        return re.sub(r"\d+", "#", _plain(line.text))

    seen: Counter = Counter()
    for page in pages:
        seen.update({shape(line) for line in edges(page["lines"])})
    often = {s for s, count in seen.items() if count >= 3 and count > len(pages) / 2}
    said = set()
    for page in pages:
        for line in edges(page["lines"]):
            if shape(line) in often:
                if shape(line) not in said:
                    said.add(shape(line))
                    cut.note(f"A line that stands on {seen[shape(line)]} pages is not in the pieces: {line.text}")
                page["lines"] = [other for other in page["lines"] if other is not line]
        contents = [line for line in page["lines"] if re.search(r"(?:\.\s?){5,}\s*(?:\|\s*)?\d+$", line.text)]
        if contents:
            cut.left_out("Lines of a table of contents", len(contents))
            page["lines"] = [line for line in page["lines"] if line not in contents]


# -- the process of its own

def _in_own_process(path: Path) -> dict:
    # -I, and not -m: Python would load a file named like one of its own modules from the folder this runs in.
    start = "import sys; sys.path.insert(0, sys.argv[1]); from project_wiki import pdf; pdf.main(sys.argv[2])"
    command = [sys.executable, "-I", "-B", "-c", start, str(Path(__file__).resolve().parent.parent), str(path)]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        started, stopped = time.monotonic(), ""
        while True:
            try:
                out, errors = child.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() - started > SECONDS:
                    stopped = f"it took longer than {SECONDS // 60} minutes"
                elif _megabytes(child.pid) > MEGABYTES:
                    stopped = f"it used more than {MEGABYTES} MB of memory"
                if stopped:
                    child.kill()
                    child.communicate()
                    raise Problem(f"Reading the PDF was stopped because {stopped}.")
    if child.returncode:
        lines = errors.decode("utf-8", "replace").strip().splitlines()
        raise Problem(lines[-1] if lines else "The PDF could not be read.")
    return json.loads(out)


def _megabytes(pid: int) -> float:
    # A limit set on the process itself has no effect on macOS, so its size is asked for from outside.
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return int(out) / 1024 if out.isdigit() else 0


def _extract(path: str) -> dict:
    sys.path[:0] = [str(p) for p in _VENDOR.glob("*.whl")]
    import logging

    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    said: list[str] = []
    listener = logging.Handler()
    listener.emit = lambda record: said.append(record.getMessage())
    logging.getLogger("pypdf").addHandler(listener)
    logging.getLogger("pypdf").propagate = False
    try:
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            raise SystemExit("The PDF is locked with a password. Save a copy without one and add that.")
        count = len(reader.pages)
    except PdfReadError as error:
        raise SystemExit(f"The PDF could not be opened: {error}")
    except Exception as error:  # pypdf names a missing decryption package in an error class of its own
        if "cryptography" in str(error):
            raise SystemExit("The PDF is encrypted. Open it, print or export it to a new PDF, and add that.")
        raise SystemExit(f"The PDF could not be opened: {type(error).__name__}: {error}")
    pages = []
    for i in range(count):
        said.clear()
        out = {"lines": [], "pictures": [], "drawn": 0, "mark": "", "trouble": [], "over": [], "links": []}
        pages.append(out)
        try:
            page = reader.pages[i]
            out["lines"], trouble = _lines(page)
            out["trouble"] += trouble
        except Exception as error:
            out["trouble"].append(f"could not be read whole ({type(error).__name__}: {error})")
            continue
        if any("uninterpretable" in line for line in said):
            out["trouble"].append("some text is in a font whose letters the file does not name. It is not in the pieces. Look at the page.")
        if any("Rotated" in line for line in said):
            out["trouble"].append("some text is turned on its side. It is not in the pieces. Look at the page.")
        try:
            out["pictures"], out["drawn"] = _pictures(page), _drawn(page)
            content = page.get_contents()
            out["mark"] = hashlib.sha256(content.get_data() if content is not None else b"").hexdigest()[:12]
        except Exception as error:
            out["trouble"].append(f"its pictures could not be read ({type(error).__name__}: {error})")
        try:
            out["over"], out["links"] = _laid_over(page)
        except Exception as error:
            out["trouble"].append(f"its comments and links could not be read ({type(error).__name__}: {error})")
    info = reader.metadata or {}
    when = re.match(r"D:(\d{4})(\d\d)(\d\d)", str(info.get("/ModDate") or info.get("/CreationDate") or ""))
    try:
        attached = [str(name) for name in reader.attachments]
    except Exception as error:
        attached = [f"their names could not be read ({type(error).__name__}: {error})"]
    return {"title": str(info.get("/Title") or ""), "date": "-".join(when.groups()) if when else "", "pages": pages, "bookmarks": _bookmarks(reader), "attached": attached}


def _lines(page) -> tuple[list, list[str]]:
    """[distance from the top, size of the letters, [[left, right, text] for each cell]] for each line of the page.

    pypdf's own layout text is made from these groups. It keeps neither the sizes nor the exact gaps, so this takes
    them one step earlier, from functions pypdf calls internal. The bundled copy is fixed to one version for that.
    """
    from pypdf import _page
    from pypdf.generic import ContentStream

    plain = page.extract_text() or ""
    contents = page.get("/Contents")
    lines = []
    if contents is not None:
        operations = ContentStream(contents.get_object(), page.pdf, "bytes").operations
        fonts = _page._create_fonts(_page._get_font_resources(_page._get_page_resources(page)))
        bars = _bars(operations)
        lines = [line for ops in _text_lines(operations, fonts) if (line := _cells(ops, bars))]
    # The layout step does not look inside parts that a page takes in from elsewhere in the file; the plain one does.
    missed = len("".join(plain.split())) - sum(len("".join(cell[2].split())) for line in lines for cell in line[2])
    if missed > max(20, 0.05 * len(plain)):
        lines = [[1.2 * i, 1.0, [[0, len(line), line.strip()]]] for i, line in enumerate(plain.split("\n")) if line.strip()]
        return lines, ["its layout could not be read, so its lines may stand in another order than on the page"] if lines else []
    return lines, []


def _text_lines(operations, fonts) -> list[list[dict]]:
    """The text the page shows, as pypdf groups it, with its place on the page. One list for each line."""
    from pypdf._text_extraction._layout_mode import _fixed_width_page as layout

    state = layout.TextStateManager()
    groups: list = []
    steps = iter(operations)
    for operands, operator in steps:
        if operator in (b"BT", b"q"):
            groups += layout.recurse_to_target_op(steps, state, b"ET" if operator == b"BT" else b"Q", fonts)[0]
        elif operator == b"Tf":
            layout.set_font_operation(state, fonts, operands)
        else:
            state.set_state_param(operator, operands)
    groups = sorted((g for g in groups if g["text"].strip()), key=lambda g: (-g["ty"] * g["flip_sort"], g["tx"]))
    return list(layout.y_coordinate_groups(groups).values()) if groups else []


def _cells(ops: list[dict], bars: list[tuple[float, float, float]]) -> list:
    """One line of the page: the groups of text that stand close together joined, those apart as cells."""
    largest = max(ops, key=lambda op: len(op["text"].strip()))
    size = abs(largest["font_height"]) or 1.0
    cells: list[list] = []
    for op in ops:
        wide = (op["displaced_tx"] - op["tx"]) / len(op["text"])
        through = [(left, right) for left, right, y in bars if 0.12 * size < (y - op["ty"]) * op["flip_sort"] < 0.55 * size]
        for part in re.finditer(r"\S+(?:\s{1,3}\S+)*", op["text"]):
            left, right = op["tx"] + part.start() * wide, op["tx"] + part.end() * wide
            text = " ".join(part[0].split())
            if cells and cells[-1][2].endswith(text) and abs(left - cells[-1][3]) < 0.2 * size:
                continue  # drawn twice, to make it look bold
            text = _crossed_out(text, left, wide, through)
            gap = left - cells[-1][1] if cells else 0
            if cells and gap < size:
                spaced = gap > 0.12 * size or part.start() > 0 or cells[-1][4]
                cells[-1][2] = f"{cells[-1][2]}{' ' if spaced else ''}{text}".replace("~~ ~~", " ")
                cells[-1][1], cells[-1][3] = max(right, cells[-1][1]), left
            else:
                cells.append([left, right, text, left, False])
            cells[-1][4] = part.end() < len(op["text"])
    return [-largest["ty"] * largest["flip_sort"], size, [cell[:3] for cell in cells]] if cells else []


def _crossed_out(text: str, left: float, wide: float, through: list[tuple[float, float]]) -> str:
    """The text with ~~ around the words that a drawn line goes through."""
    if not through:
        return text
    out = []
    for word in re.finditer(r"\S+", text):
        middle = left + (word.start() + word.end()) / 2 * wide
        out.append(f"~~{word[0]}~~" if any(a <= middle <= b for a, b in through) else word[0])
    return " ".join(out).replace("~~ ~~", " ")


def _bars(operations) -> list[tuple[float, float, float]]:
    """The thin level lines drawn on the page: where each starts, ends, and its height on the page."""
    matrix, kept = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), []
    at, bars = (0.0, 0.0), []

    def place(x, y):
        return matrix[0] * x + matrix[2] * y + matrix[4], matrix[1] * x + matrix[3] * y + matrix[5]

    for operands, operator in operations:
        if operator == b"q":
            kept.append(matrix)
        elif operator == b"Q" and kept:
            matrix = kept.pop()
        elif operator == b"cm":
            a, b, c, d, e, f = (float(n) for n in operands)
            m = matrix
            matrix = (a * m[0] + b * m[2], a * m[1] + b * m[3], c * m[0] + d * m[2], c * m[1] + d * m[3], e * m[0] + f * m[2] + m[4], e * m[1] + f * m[3] + m[5])
        elif operator in (b"m", b"l", b"re"):
            numbers = [float(n) for n in operands]
            start = place(numbers[0], numbers[1]) if operator != b"l" else at
            end = place(numbers[0] + numbers[2], numbers[1] + numbers[3]) if operator == b"re" else place(numbers[0], numbers[1])
            if operator != b"m" and abs(end[1] - start[1]) < 2 and abs(end[0] - start[0]) > 2:
                bars.append((min(start[0], end[0]), max(start[0], end[0]), (start[1] + end[1]) / 2))
            at = end if operator != b"re" else start
    return bars


def _bookmarks(reader) -> list[dict]:
    out = []

    def walk(items, level):
        for item in items:
            if isinstance(item, list):
                walk(item, level + 1)
            else:
                page = reader.get_destination_page_number(item)
                if page is not None and page >= 0:
                    out.append({"level": level, "title": str(item.title), "page": page + 1})

    try:
        walk(reader.outline, 1)
    except Exception:  # a broken list of bookmarks costs the headings, not the text
        pass
    return out


def _pictures(page) -> list[str]:
    """A short mark of each picture on the page, made from its bytes. Lines and icons under 40 pixels are left out."""
    marks, seen = [], set()

    def walk(resources, depth):
        found = resources.get("/XObject") if resources else None
        for ref in (found.get_object().values() if found else ()):
            item = ref.get_object()
            if id(item) in seen or depth > 5:
                continue
            seen.add(id(item))
            if item.get("/Subtype") == "/Image":
                if int(item.get("/Width", 0)) >= 40 and int(item.get("/Height", 0)) >= 40:
                    marks.append(hashlib.sha256(item._data).hexdigest()[:12])
            elif item.get("/Subtype") == "/Form" and "/Resources" in item:
                walk(item["/Resources"].get_object(), depth + 1)

    walk(page.get("/Resources", {}).get_object(), 0)
    return marks


def _laid_over(page) -> tuple[list[str], list[str]]:
    """What kinds of marks lie over the page, outside its own text, and the addresses its links lead to."""
    kinds, addresses = set(), set()
    marks = page.get("/Annots")
    for ref in marks.get_object() if marks is not None else ():
        mark = ref.get_object()
        kind = mark.get("/Subtype")
        if kind == "/Link":
            action = mark["/A"].get_object() if "/A" in mark else {}
            addresses.add(str(action.get("/URI") or ""))
        elif kind == "/Widget":
            parent = mark["/Parent"].get_object() if "/Parent" in mark else {}
            if (mark.get("/V") or parent.get("/V") or "/Off") != "/Off":
                kinds.add("fields")
        elif kind != "/Popup":  # the window of a comment that is there itself
            kinds.add("crossed" if kind == "/StrikeOut" else "comments")
    return sorted(kinds), sorted(addresses)


def _drawn(page) -> int:
    """Whether the page holds curves or slanted lines, as a diagram does and a table or an underline does not."""
    content = page.get_contents()
    if content is None:
        return 0
    curves = slants = 0
    at = (0.0, 0.0)
    for operands, operator in content.operations:
        if operator in (b"c", b"v", b"y"):
            curves += 1
        elif operator in (b"m", b"l"):
            to = (float(operands[0]), float(operands[1]))
            if operator == b"l" and abs(to[0] - at[0]) > 1 and abs(to[1] - at[1]) > 1:
                slants += 1
            at = to
    return int(curves >= 8 or slants >= 4)


def main(path: str) -> None:
    json.dump(_extract(path), sys.stdout)
