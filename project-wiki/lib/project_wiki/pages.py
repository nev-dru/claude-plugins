"""A wiki page: its properties, the pieces it points at, and the words it quotes.

The pages belong to the user. This reads the few flat properties it needs and changes one property at a time in the
text itself, so comments, order and anything it does not understand stay as they are.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

_KEY = re.compile(r"^([A-Za-z_][\w -]*):(?:\s+(.*))?$")


def split(text: str) -> tuple[list[str], str]:
    """The lines of the properties and the rest of the page."""
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        for i, line in enumerate(lines[1:], 1):
            if line.strip() == "---":
                return lines[1:i], "\n".join(lines[i + 1:])
    return [], text


def properties(text: str) -> dict:
    out: dict = {}
    key = ""
    for line in split(text)[0]:
        match = _KEY.match(line)
        if match:
            key, value = match[1], (match[2] or "").strip()
            out[key] = [_plain(v) for v in _parts(value[1:-1])] if value.startswith("[") and value.endswith("]") and not value.startswith("[[") else _plain(value)
        elif key and re.match(r"\s*- ", line):
            if not isinstance(out[key], list):
                out[key] = []
            out[key].append(_plain(line.strip()[2:].strip()))
    return out


def _plain(value: str) -> str:
    if value[:1] == '"':
        end = re.match(r'"(?:[^"\\]|\\.)*"', value)
        try:
            return json.loads(end[0]) if end else value
        except ValueError:
            return value.strip('"')
    if value[:1] == "'":
        end = re.match(r"'((?:[^']|'')*)'", value)
        return end[1].replace("''", "'") if end else value
    return re.sub(r"\s+#.*$", "", value)


def _parts(inner: str) -> list[str]:
    return [part.strip() for part in re.findall(r'(?:"(?:[^"\\]|\\.)*"|\'[^\']*\'|[^,])+', inner) if part.strip()]


def write_property(name: str, value) -> list[str]:
    if isinstance(value, list):
        return [f"{name}:"] + [f"  - {_quoted(str(item))}" for item in value]
    return [f"{name}: {value if isinstance(value, int) else _quoted(value)}".rstrip()]


def _quoted(value: str) -> str:
    # Anything YAML could read as another type, a list or a comment is written in quotation marks.
    if re.fullmatch(r"[A-Za-z][\w ./()-]*", value) and not value.endswith(" ") and value.lower() not in ("true", "false", "yes", "no", "null", "on", "off", "y", "n"):
        return value
    return value if re.fullmatch(r"\d{4}-\d\d-\d\d", value) else json.dumps(value, ensure_ascii=False)


def set_property(text: str, name: str, value) -> str:
    """The page with one property written, or taken out when the value is None or an empty list."""
    new = write_property(name, value) if value not in (None, []) else []
    lines, body = split(text)
    if not lines and body == text:
        return "\n".join(["---", *new, "---", text]) if new else text
    at = next((i for i, line in enumerate(lines) if (m := _KEY.match(line)) and m[1] == name), None)
    if at is None:
        lines = lines + new
    else:
        end = at + 1
        while end < len(lines) and re.match(r"\s+\S|- ", lines[end]):
            end += 1
        lines = lines[:at] + new + lines[end:]
    return "\n".join(["---", *lines, "---", body])


# -- pointers to pieces

@dataclass
class Pointer:
    doc: str
    version: int  # 0 for the current one
    n: int
    line: int

    def __str__(self) -> str:
        return f"{self.doc}{f'-v{self.version}' if self.version else ''}#p{self.n}"


_POINTER = re.compile(
    r"(?:(\[\[)(?:[^\]|#\[]*/)?|(?<![\w/.-])(?:pieces/(?:earlier/)?)?)"
    r"([a-z0-9][a-z0-9-]*?)(?:-v(\d+))?(?:\.md)?#p(\d+)\b(?:\s?(?:-|–|to)\s?p(\d+)\b)?"
)


def pointers(text: str, docs) -> list[Pointer]:
    """Every pointer to a piece: [[prd#p12]], prd#p12, [[prd-v1#p12]], prd#p3-p7.

    Outside [[ ]], only the name of a saved document makes one: "#p12" also ends web addresses. The list under
    check_again is the program's own, and says which pointers to look at again.
    """
    out = []
    lines = text.split("\n")
    head = len(split(text)[0])
    inside = False
    for number, line in enumerate(lines, 1):
        if 1 < number <= head + 1:
            key = _KEY.match(line)
            inside = key[1] == "check_again" if key else inside
            if inside:
                continue
        for m in _POINTER.finditer(line):
            if m[1] or m[2] in docs:
                last = int(m[5]) if m[5] and int(m[4]) < int(m[5]) < int(m[4]) + 1000 else int(m[4])
                out += [Pointer(m[2], int(m[3] or 0), n, number) for n in range(int(m[4]), last + 1)]
    return out


@dataclass
class Quote:
    text: str
    line: int
    block: tuple[int, int]  # the first and last line of its paragraph


_QUOTED = re.compile(r'"([^"]+)"|\u201c([^\u201c\u201d]+)\u201d|\u201e([^\u201c\u201d\u201e]+)[\u201c\u201d]')


def quotes(text: str) -> list[Quote]:
    """Every text in double quotation marks, and every block quote. Code is left out: its quotation marks are its own."""
    head = len(split(text)[0])
    lines = text.split("\n")
    if head or text.startswith("---\n"):
        lines[: head + 2] = [""] * min(head + 2, len(lines))
    fence = ""
    for i, line in enumerate(lines):
        mark = re.match(r"\s*(`{3,}|~{3,})", line)
        if fence:
            fence = "" if mark and mark[1].startswith(fence) else fence
            lines[i] = ""
        elif mark:
            fence, lines[i] = mark[1], ""
        else:
            lines[i] = re.sub(r"(`+)(?!`).*?(?<!`)\1(?!`)", lambda m: " " * len(m[0]), line)
    out = []
    start = 0
    while start < len(lines):
        if not lines[start].strip():
            start += 1
            continue
        quoted = lines[start].lstrip().startswith(">")
        end = start
        # Each item of a list and each row of a table is a paragraph of its own: it carries its own pointer.
        while end + 1 < len(lines) and lines[end + 1].strip() and lines[end + 1].lstrip().startswith(">") == quoted and (
                quoted or not re.match(r"\s*(?:[-*+]|\d+[.)])\s|\s*\||#", lines[end + 1])):
            end += 1
        block = (start + 1, end + 1)
        if quoted:
            said = [re.sub(r"^\s*(?:>\s?)+", "", line) for line in lines[start:end + 1]]
            said = [re.sub(r"!?\[\[[^\]]*\]\]", "", line).strip(" -–—()") if re.search(r"\[\[[^\]]*#p\d+", line) else line for line in said]
            if not (said[0].startswith("[!") and not any(s.strip() for s in said[1:])):
                words = " ".join(s for s in said if s.strip() and not re.match(r"\[!\w+\]", s)).strip()
                if words:
                    out.append(Quote(words.strip('"\u201c\u201d'), start + 1, block))
        else:
            joined = "\n".join(lines[start:end + 1])
            for m in _QUOTED.finditer(joined):
                words = m[1] or m[2] or m[3]
                if len(words.strip()) > 1:
                    out.append(Quote(" ".join(words.split()), start + 1 + joined[: m.start()].count("\n"), block))
        start = end + 1
    return out
