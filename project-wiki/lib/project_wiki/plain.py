"""Markdown and plain text."""
from __future__ import annotations

import re

from .pieces import Cutter

_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_ITEM = re.compile(r"^\s*(?:[-*+•]|(\d{1,4}[.)]|[a-z][.)]))\s+(.*)$")
_IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?[^)]*\)|!\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$|^\s*\|\s*:?-{2,}:?\s*\|\s*$")


def read_markdown(text: str, cut: Cutter, pictures) -> None:
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[0].strip() == "---" and "---" in [line.strip() for line in lines[1:]]:
        end = [line.strip() for line in lines].index("---", 1)
        cut.text("\n".join(lines[1:end]), kind="properties")
        lines = lines[end + 1:]
    block: list[str] = []
    number = ""
    titles: list[str] = []

    def heading_at(level: int, text: str) -> None:
        titles.extend([text] if level == 1 else [])
        cut.heading(level, text)

    def flush() -> None:
        nonlocal block, number
        joined, block, mark, number = "\n".join(block), [], number, ""
        cut.text(re.sub(r"(?<! {2})\n", " ", _IMAGE.sub("", joined)), number=mark)
        for alt, address, embed in _IMAGE.findall(joined):
            address = address or embed
            image = pictures(address)
            if image is None:
                cut.note(f"A picture is not with the file: {alt or address} ({address[:200]})")
            else:
                cut.picture(image, address.split("?")[0].rsplit("/", 1)[-1], alt)

    i = 0
    while i < len(lines):
        line = lines[i]
        fence, heading, item = _FENCE.match(line), _HEADING.match(line), _ITEM.match(line)
        if fence:
            flush()
            end = next((j for j in range(i + 1, len(lines)) if lines[j].strip().startswith(fence[1]) and not lines[j].strip().strip(fence[1][0])), len(lines))
            cut.text("\n".join(lines[i + 1:end]), kind="code")
            i = end + 1
            continue
        if heading:
            flush()
            heading_at(len(heading[1]), heading[2])
        elif block and not item and re.fullmatch(r"\s{0,3}(=+|-{2,})\s*", line):
            words, block = " ".join(block), []
            heading_at(1 if "=" in line else 2, words)
        elif "|" in line and i + 1 < len(lines) and _TABLE_RULE.match(lines[i + 1]):
            flush()
            end = i + 2
            while end < len(lines) and "|" in lines[end] and lines[end].strip():
                end += 1
            cut.table([_cells(row) for row in [line] + lines[i + 2:end]], header=True)
            i = end
            continue
        elif not line.strip() or re.fullmatch(r"\s{0,3}([-*_])(\s*\1){2,}\s*", line):
            flush()
        elif item:
            flush()
            number = (item[1] or "").rstrip(".)")
            block = [item[2]]
        else:
            block.append(re.sub(r"^\s*(>\s?)+", "", line).lstrip() + ("  " if line.endswith("  ") else ""))
        i += 1
    flush()
    if len(titles) == 1:
        cut.title = titles[0]


def _cells(row: str) -> list[str]:
    row = row.strip()
    row = row[1:] if row.startswith("|") else row
    row = row[:-1] if row.endswith("|") and not row.endswith("\\|") else row
    return [re.sub(r"<br\s*/?>", "\n", cell.replace("\\|", "|")).strip() for cell in re.split(r"(?<!\\)\|", row)]


# "10:42 Dana: …", "[2026-03-02 10:42] …" and "Dana Reyes: …" start a new line of a chat or of minutes.
_SPEAKS = re.compile(r"^\s*(?:\[?\d{1,4}[-:/.]\d\d\b|[A-Z][\w.'-]*(?: [A-Z][\w.'-]*){0,2}:\s)")


def read_text(text: str, cut: Cutter) -> None:
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        groups: list[list[str]] = []
        for line in block.split("\n"):
            if line.strip() and (not groups or _ITEM.match(line) or _SPEAKS.match(line)):
                groups.append([line])
            elif line.strip():
                groups[-1].append(line)
        for lines in groups:
            item = _ITEM.match(lines[0])
            number = (item[1] or "").rstrip(".)") if item else ""
            first = item[2] if item else lines[0]
            if _wrapped(lines) or (item and all(line[0].isspace() for line in lines[1:])):
                cut.text(" ".join([first] + [line.strip() for line in lines[1:]]), number=number)
                continue
            cut.text(first, number=number)
            for line in lines[1:]:
                cut.text(line)


def _wrapped(lines: list[str]) -> bool:
    """Whether the lines are one paragraph broken to a width, and not one thing on each line.

    A program that breaks lines puts each word on the line where it still fits. And in a list of sentences every
    line ends one, which a broken paragraph does not do at every break.
    """
    lines = [line.rstrip() for line in lines]
    width = max(len(line) for line in lines)
    breaks = list(zip(lines, lines[1:]))
    return bool(breaks) and 40 <= width <= 200 and all(len(line) + 1 + len(after.split()[0]) > width for line, after in breaks) and not all(
        re.search(r"[.!?:;][\"')]*$", line) and after.lstrip()[:1].isupper() for line, after in breaks)
