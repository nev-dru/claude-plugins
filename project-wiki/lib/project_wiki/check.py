"""The check: every page points at real pieces, every quote is in its source, and no saved file was changed."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from . import Problem, pages
from .compare import words
from .pieces import Piece, ranges
from .wiki import KINDS, Wiki, _sha256, read, text_hash

MOST_STATUS_LINES = 40


@dataclass
class Result:
    problems: list[str] = field(default_factory=list)
    open: list[str] = field(default_factory=list)  # not wrong, but not finished
    pages: int = 0
    pointers: int = 0
    quotes: int = 0


def plain(text: str) -> str:
    """The text without the marks that show how it looks, so that a quote need not repeat them."""
    text = re.sub(r"\*\*|__|`|(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)", "", text)
    return words(re.sub(r"\\([<>*_\[\]|#])", r"\1", text)).casefold()


class _Sources:
    """The pieces of each version, read once."""

    def __init__(self, wiki: Wiki):
        self.wiki, self.versions, self._read = wiki, wiki.versions(), {}

    def pieces(self, doc: str, version: int = 0) -> dict[int, Piece]:
        if (doc, version) not in self._read:
            try:
                self._read[doc, version] = {p.n: p for p in self.wiki.pieces(doc, version)}
            except Problem:
                self._read[doc, version] = {}
        return self._read[doc, version]

    def everything(self):
        return ((f"{doc}#p{n}", piece) for doc in self.versions for n, piece in self.pieces(doc).items())


def holds(piece: Piece, quote: str) -> str:
    """"yes", "struck" when the words are there but crossed out, or ""."""
    parts = [plain(part).strip(" .,;:") for part in re.split(r"\[?(?:\.\.\.|…)\]?", quote)]
    parts = [part for part in parts if part]

    def inside(text: str) -> bool:
        at = 0
        for part in parts:
            found = text.find(part, at)
            if found < 0:
                return False
            at = found + len(part)
        return bool(parts)

    if inside(plain(re.sub(r"~~.*?~~", " ", piece.text, flags=re.S))) or inside(plain(piece.text)):
        return "yes"
    return "struck" if inside(plain(piece.text.replace("~~", ""))) else ""


def check_page(wiki: Wiki, path, sources: _Sources, result: Result, waiting_counts: bool = True) -> None:
    """waiting_counts: on a page marked check_again, a pointer or quote that fits the version before is open, not wrong."""
    name, text = wiki.name(path), read(path)
    facts = pages.properties(text)
    marked = bool(facts.get("check_again")) and waiting_counts
    found = pages.pointers(text, sources.versions)
    result.pages += 1
    result.pointers += len(found)

    def before(doc: str) -> dict[int, Piece]:
        return {n: p for v in sources.versions.get(doc, [])[:-1] for n, p in sources.pieces(doc, v.number).items()} if marked else {}

    by_line = defaultdict(list)
    broken = set()
    named: dict[str, Piece] = {}
    for pointer in found:
        if pointer.doc not in sources.versions:
            broken.add(pointer.line)
            result.problems.append(f"{name}:{pointer.line}: {pointer} names no saved document")
            continue
        piece = sources.pieces(pointer.doc, pointer.version).get(pointer.n)
        if piece is None and not pointer.version and pointer.n in before(pointer.doc):
            piece = before(pointer.doc)[pointer.n]
        elif piece is None:
            broken.add(pointer.line)
            gone = next((v.number for v in reversed(sources.versions[pointer.doc]) if pointer.n in sources.pieces(pointer.doc, v.number)), 0)
            result.problems.append(f"{name}:{pointer.line}: there is no piece {pointer}" + (
                f". It was last in version {gone}: point at {pointer.doc}-v{gone}#p{pointer.n} if you mean that one" if gone and not pointer.version else ""))
            continue
        named[str(pointer)] = piece
        by_line[pointer.line].append((str(pointer), piece))

    for quote in pages.quotes(text):
        result.quotes += 1
        near = [entry for line in range(quote.block[0], quote.block[1] + 1) for entry in by_line[line]]
        if not near and broken & set(range(quote.block[0], quote.block[1] + 1)):
            continue  # its own pointer is already listed as wrong
        shown = quote.text if len(quote.text) <= 90 else quote.text[:89] + "…"
        candidates = near or list(named.items())
        answers = [(holds(piece, quote.text), label, piece) for label, piece in candidates]
        good = [(label, piece) for answer, label, piece in answers if answer == "yes"]
        if good:
            for label, piece in good[:1]:
                if piece.get("from_picture"):
                    result.open.append(f"{name}:{quote.line}: the quote \"{shown}\" rests on words an AI read from a picture ({label}). Compare it with the picture")
            continue
        if any(holds(before(label.split('#')[0]).get(piece.n, Piece("")), quote.text) == "yes" for label, piece in candidates):
            continue  # the page is marked, and says already what to look at
        struck = next((label for answer, label, _ in answers if answer == "struck"), "")
        if struck:
            result.problems.append(f"{name}:{quote.line}: the quote \"{shown}\" leaves out that words are crossed out in {struck}")
            continue
        elsewhere = [label for label, piece in sources.everything() if holds(piece, quote.text) == "yes"][:3]
        hint = f". These words are in {', '.join(elsewhere)}" if elsewhere else _over_two(sources, quote.text)
        where = f"is not in {', '.join(label for label, _ in candidates[:4])}" if candidates else "has no pointer to a piece in its paragraph or page"
        result.problems.append(f"{name}:{quote.line}: the quote \"{shown}\" {where}{hint}")

    folder = name.split("/")[0]
    if folder in KINDS and "/" in name and not found and facts.get("assumed", "").lower() != "true" and not re.search(r"`[^`\s]+\.\w+:\d+", text):
        result.problems.append(f"{name}: names no piece and no line of code. Point at what it rests on, or write `assumed: true` in its properties")
    if facts.get("check_again") and waiting_counts:
        reasons = facts["check_again"] if isinstance(facts["check_again"], list) else [facts["check_again"]]
        result.open.append(f"{name}: check again: {'; '.join(reasons)}")
    if facts.get("assumed", "").lower() == "true":
        result.open.append(f"{name}: assumed, no source yet")


def _over_two(sources: _Sources, quote: str) -> str:
    """A quote that starts in one piece and ends in the next."""
    for doc in sources.versions:
        pieces = [p for p in sources.pieces(doc).values() if p.get("kind") not in ("picture", "comment", "footnote", "endnote")]
        for one, two in zip(pieces, pieces[1:]):
            if holds(Piece(f"{one.text} {two.text}"), quote) == "yes":
                return f". It runs over {doc}#p{one.n} and p{two.n}: quote each on its own"
    return ". No saved piece has these words"


def check(wiki: Wiki) -> Result:
    result = Result()
    sources = _Sources(wiki)
    names: dict[str, list[str]] = defaultdict(list)
    for doc, found in sources.versions.items():
        names[doc].append(f"pieces/{doc}.md")
        for version in found:
            original = wiki.folder / version.facts.get("file", "")
            if not original.is_file():
                result.problems.append(f"{wiki.name(version.page)}: the saved file {version.facts.get('file')} is gone")
            elif _sha256(original) != version.facts.get("sha256"):
                result.problems.append(f"{version.facts['file']}: the saved file was changed after it was saved")
            pieces = wiki.pieces_file(doc, version.number)
            if pieces is None:
                result.problems.append(f"{wiki.name(version.page)}: the pieces of version {version.number} are gone")
                continue
            text = read(pieces)
            body = text[m.start():] if (m := re.search(r"^## p\d+$", text, re.M)) else ""
            if text_hash(body) != pages.properties(text).get("text_hash"):
                result.problems.append(f"{wiki.name(pieces)}: the pieces were edited after they were saved")
        unread = wiki.unread(doc)
        if unread:
            result.open.append(f"{doc}, version {found[-1].number}: not read yet: {ranges(unread)}")
    for path in sorted((wiki.folder / "pieces").glob("*.md")):
        noted = pages.properties(read(path))
        newest = max((v.number for v in sources.versions.get(noted.get("doc", ""), [])), default=0)
        if noted.get("version", "").isdigit() and int(noted["version"]) > newest:
            result.problems.append(f"{wiki.name(path)}: saving version {noted['version']} was stopped half way. Add the file again")

    for path in wiki.user_pages():
        names[path.stem.lower()].append(wiki.name(path))
        check_page(wiki, path, sources, result)
    for found in names.values():
        if len(found) > 1:
            result.problems.append(f"{' and '.join(found)} have the same name, so a link to one can open the other. Rename one")
    status = wiki.folder / "STATUS.md"
    if not status.is_file():
        result.problems.append("STATUS.md is missing. The next session starts from it")
    else:
        count = len(pages.split(read(status))[1].strip().split("\n"))
        if count > MOST_STATUS_LINES:
            result.problems.append(f"STATUS.md has {count} lines. Keep it to {MOST_STATUS_LINES}: move what is settled to its own page")
    return result
