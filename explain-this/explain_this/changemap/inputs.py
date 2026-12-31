"""What one area's call is shown, and so what its sentences may quote: the area's changed code within a
budget, its documents as outlines, the commit messages that touch it, passages of unchanged documents
that name its files, and the reasons the session that wrote the change passed in. Lock files and test
data are named with their line counts and never sent."""

import posixpath
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from explain_this.adapters.git import Commit
from explain_this.adapters.roles import file_role
from explain_this.changemap.digest import Gap, Shown, gap_of, head_of, outline
from explain_this.changemap.files import first_sent, is_lock_file
from explain_this.changemap.model import FileRow, Place, Sent, SourceKind
from explain_this.pipeline.concepts import Unit
from explain_this.tokens import estimate

WHOLE = 1_000_000  # a line cap no unit reaches
# Line caps tried in turn until an area's units fit its budget: every definition keeps its first lines
# rather than some being shown whole and others not at all.
_CODE_CAPS = (WHOLE, 200, 120, 80, 50, 30, 20, 12, 8, 5, 3, 1)
_OUTLINE_CAPS = (60, 40, 25, 15, 8, 4, 2, 1)
_TEST_CAP = 12  # once code must be cut, a test is shown by its name and first lines
_COMMITS = 8
_MESSAGE_CHARS = 1500
_SESSION_CHARS = 6000
_PASSAGES = 6
_PASSAGE_CHARS = 500
_NAMES = 20
# File names too common to mean one file when a document mentions them without a folder.
_COMMON_NAMES = frozenset(
    ["__init__.py", "index.js", "index.ts", "main.py", "main.go", "mod.rs", "README.md", "Makefile"]
)
_SHOWN_AS: dict[Sent, str] = {
    "full": "shown in full",
    "part": "shown in part",
    "outline": "shown as an outline",
    "summary": "not shown",
}


@dataclass(frozen=True)
class Extra:
    """Text that may be quoted but is no unit of the index."""

    id: str
    kind: SourceKind
    label: str  # how the page names it; for a passage, the kind of document, placed by its line
    text: str
    place: Place | None = None  # where `text` starts, when it is in a file


@dataclass(frozen=True)
class Material:
    """What every area's input is cut from."""

    change: str
    units: dict[str, list[Unit]]  # the changed units of each path
    gaps: dict[str, list[Gap]]  # the changed lines of each path outside its changed definitions
    commits: list[Commit]
    documents: dict[str, str] = field(default_factory=dict[str, str])  # unchanged documents, path → text
    session: str = ""
    budget: int = 8000

    def all_units(self) -> list[Unit]:
        return [u for units in self.units.values() for u in units]

    def carried(self) -> int:
        """Tokens one area's request can hold besides its units: commit messages, passages, the session's
        reasons, its headings and file list."""
        messages = min(_COMMITS * _MESSAGE_CHARS, sum(len(c.message()) for c in self.commits))
        passages = _PASSAGES * _PASSAGE_CHARS if self.documents else 0
        return (messages + passages + min(len(self.session), _SESSION_CHARS)) // 4 + 400

    def per_area_at_most(self) -> int:
        """The most tokens of units one area is shown: code up to the budget, outlines up to a quarter."""
        return self.budget + self.budget // 4

    def shown_at_most(self) -> int:
        """Tokens of every unit that could be shown, were each shown whole."""
        units = sum(
            estimate(u.render())
            for units in self.units.values()
            for u in units
            if first_sent(u.path) != "summary"
        )
        return units + sum(gap_of(g, WHOLE).cost() for found in self.gaps.values() for g in found)


@dataclass(frozen=True)
class AreaInput:
    title: str
    rows: list[FileRow]
    request: str
    units: frozenset[str]  # keys of the units shown: the only ones its sentences may cite
    extras: dict[str, Extra]


def _pack[T: (Unit, Unit | Gap)](
    units: list[T], budget: int, caps: tuple[int, ...], show: Callable[[T, int], Shown]
) -> list[Shown]:
    """Every unit under the first cap that fits the budget; under the last cap, as many as fit."""
    shown: list[Shown] = []
    for cap in caps:
        shown = [show(u, cap) for u in units]
        if sum(s.cost() for s in shown) <= budget:
            return shown
    kept: list[Shown] = []
    used = 0
    for s in shown:
        if used + s.cost() > budget:
            break
        kept.append(s)
        used += s.cost()
    return kept


def _code(unit: Unit | Gap, cap: int) -> Shown:
    is_test = file_role(unit.path) == "test"
    cap = min(cap, _TEST_CAP) if is_test and cap < WHOLE else cap
    return gap_of(unit, cap) if isinstance(unit, Gap) else head_of(unit, cap)


def _in_order(units: list[Unit | Gap]) -> list[Unit | Gap]:
    """Code that ships before tests, so a tight budget cuts the tests first."""
    return sorted(units, key=lambda u: (file_role(u.path) == "test", u.path, u.start_line))


def _sent(path: str, shown: dict[str, Shown], units: list[Unit]) -> Sent:
    first = first_sent(path)
    if first == "summary" or not units:
        return "summary"  # also an empty file, or one whose changed lines are all removals of whole lines
    mine = [shown[u.key] for u in units if u.key in shown]
    if len(mine) == len(units) and all(s.whole() for s in mine):
        return "full"
    return "outline" if first == "outline" else "part"


def _file_line(row: FileRow) -> str:
    what = _SHOWN_AS[row.sent]
    if row.sent == "summary":
        what += ": " + ("a lock file" if is_lock_file(row.path) else f"{row.role}, named only")
    return f"- {row.path} ({row.role}, {row.status}, +{row.added} -{row.removed}), {what}"


# -- reasons someone wrote down -----------------------------------------------------------------------
def _commit_extras(commits: list[Commit], paths: set[str]) -> tuple[list[str], dict[str, Extra]]:
    touching = [(len(paths.intersection(c.files)), c) for c in commits]
    ranked = sorted((t for t in touching if t[0]), key=lambda t: -t[0])[:_COMMITS]
    blocks: list[str] = []
    extras: dict[str, Extra] = {}
    for n, c in ranked:
        text = c.message()[:_MESSAGE_CHARS]
        extra = Extra(f"commit:{c.sha[:7]}", "commit", f"commit {c.sha[:7]}: {c.subject}", text)
        extras[extra.id] = extra
        blocks.append(f"### {extra.id}  (touches {n} of this area's files)\n{text}")
    return blocks, extras


def doc_word(path: str) -> str:
    low = path.lower()
    if "plan" in low:
        return "plan"
    if "spec" in low or "design" in low:
        return "spec"
    return "document"


def _names_for(paths: set[str]) -> dict[str, str]:
    """What a document may call each file: its path, or its name when no other file here shares it."""
    counts = Counter(posixpath.basename(p) for p in paths)
    names = {p: p for p in paths}
    for p in paths:
        base = posixpath.basename(p)
        if counts[base] == 1 and base not in _COMMON_NAMES and len(base) >= 6:
            names[base] = p
    return names


def _paragraphs(text: str) -> list[tuple[int, str]]:
    """(first line, text) of each run of non-blank lines."""
    out: list[tuple[int, str]] = []
    start, block = 0, list[str]()
    for i, line in enumerate([*text.split("\n"), ""], 1):
        if line.strip():
            start = start or i
            block.append(line)
        elif block:
            out.append((start, "\n".join(block)))
            start, block = 0, []
    return out


def _passage_extras(documents: dict[str, str], paths: set[str]) -> tuple[list[str], dict[str, Extra]]:
    names = _names_for(paths)
    found: list[tuple[int, str, int, str]] = []
    for path, text in sorted(documents.items()):
        for line, para in _paragraphs(text):
            hits = {names[n] for n in names if n in para}
            if hits:
                found.append((-len(hits), path, line, para[:_PASSAGE_CHARS]))
    blocks: list[str] = []
    extras: dict[str, Extra] = {}
    for _, path, line, para in sorted(found)[:_PASSAGES]:
        extra = Extra(f"doc:{path}:L{line}", "document", doc_word(path), para, Place(path=path, line=line))
        extras[extra.id] = extra
        blocks.append(f"### {extra.id}\n{para}")
    return blocks, extras


def _session_extra(session: str) -> tuple[list[str], dict[str, Extra]]:
    text = session.strip()[:_SESSION_CHARS]
    if not text:
        return [], {}
    label = "the session that wrote this change, in its own words (not checked against the code)"
    return [text], {"session": Extra("session", "session", label, text)}


# -- the request --------------------------------------------------------------------------------------
def _section(title: str, blocks: list[str]) -> list[str]:
    return [f"# {title}", *blocks, ""] if blocks else []


def _left_out(units: list[Unit] | list[Unit | Gap], shown: list[Shown]) -> list[str]:
    keys = {s.unit.key for s in shown}
    names = [u.key for u in units if u.key not in keys]
    if not names:
        return []
    more = f" and {len(names) - _NAMES} more" if len(names) > _NAMES else ""
    return [f"Not shown, for size: {', '.join(names[:_NAMES])}{more}"]


@dataclass(frozen=True)
class _Reasons:
    """What someone wrote down about why, as the blocks shown and the texts that may be quoted."""

    commits: list[str]
    passages: list[str]
    session: list[str]
    extras: dict[str, Extra]


def _reasons(m: Material, paths: set[str]) -> _Reasons:
    commit_blocks, commits = _commit_extras(m.commits, paths)
    passage_blocks, passages = _passage_extras(m.documents, paths)
    session_blocks, session = _session_extra(m.session)
    return _Reasons(commit_blocks, passage_blocks, session_blocks, {**commits, **passages, **session})


def _shown_section(title: str, units: list[Unit] | list[Unit | Gap], shown: list[Shown]) -> list[str]:
    return _section(title, [*(s.render() for s in shown), *_left_out(units, shown)])


def _code_units(m: Material, rows: list[FileRow]) -> list[Unit | Gap]:
    full = [r.path for r in rows if first_sent(r.path) == "full"]
    return _in_order([u for path in full for u in [*m.units.get(path, []), *m.gaps.get(path, [])]])


def _doc_units(m: Material, rows: list[FileRow]) -> list[Unit]:
    return [u for r in rows if r.role == "docs" for u in m.units.get(r.path, []) if u.label == "new code"]


def area_input(m: Material, title: str, rows: list[FileRow], facts: list[str]) -> AreaInput:
    code, docs = _code_units(m, rows), _doc_units(m, rows)
    shown_code = _pack(code, m.budget, _CODE_CAPS, _code)
    shown_docs = _pack(docs, m.budget // 4, _OUTLINE_CAPS, outline)
    by_key = {s.unit.key: s for s in [*shown_code, *shown_docs]}
    sent = [r.model_copy(update={"sent": _sent(r.path, by_key, m.units.get(r.path, []))}) for r in rows]
    reasons = _reasons(m, {r.path for r in rows})
    request = "\n".join(
        [
            *_section("The change", [m.change.rstrip()]),
            *_section("This area", [f"Title: {title}", "Files:", *(_file_line(r) for r in sent)]),
            *_section(
                "Facts worked out from the code (shown beside your sentences)", [f"- {f}" for f in facts]
            ),
            *_shown_section("Changed code (cite these unit ids; quote exactly)", code, shown_code),
            *_shown_section(
                "Changed documents, the long ones as outlines (cite these unit ids; quote a line without "
                "its number)",
                docs,
                shown_docs,
            ),
            *_section("Commit messages (cite one by its id)", reasons.commits),
            *_section(
                "Passages of unchanged documents that name this area's files (cite by id)", reasons.passages
            ),
            *_section(
                "What the session that wrote this change said about why (cite it as `session`)",
                reasons.session,
            ),
        ]
    )
    return AreaInput(title, sent, request, frozenset(by_key), reasons.extras)
