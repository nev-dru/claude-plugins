"""Stage `map_area`: one call writes an area's sentences (what it does, why, what acts differently after
merging, where to edit). Every sentence must quote the text it rests on, and the quote is held to the
rule every lesson claim is held to: found once, word for word. One repair is asked for; what still fails
is dropped, and a reason whose quote fails is shown as a guess."""

import contextlib
import json
import re
import sqlite3
from dataclasses import dataclass

from explain_this.adapters.roles import file_role
from explain_this.changemap.inputs import AreaInput, Extra, doc_word
from explain_this.changemap.model import (
    AreaOut,
    Cited,
    EditOut,
    EditPoint,
    Place,
    Sentence,
    Source,
    Why,
    WhyOut,
)
from explain_this.llm import Caller, repair_request
from explain_this.models import Citation
from explain_this.store.queries import node_by_key
from explain_this.verify.core_rules import citation_problem, quote_problem

STAGE = "map_area"
_SENTENCES = 3  # of each kind shown for one area
_EDITS = 4
_COMMENT = re.compile(r"""^\s*(#|//|/\*|\*|--|<!--|\"\"\"|''')|\s(#|//)\s""")


# Where a sentence of prose begins: after a full stop, a blank line, or at a list item.
_BREAK = re.compile(r"(?<=[.!?])\s+|\n\s*\n|\n(?=\s*(?:[-*]|\d+[.)])\s)")
_MARKER = re.compile(r"^\s*(?:[-*]|\d+[.)]|#+)\s+")
_QUOTE_CHARS = 300  # a longer sentence is shown by the quoted words alone


class UnwrittenError(RuntimeError):
    """The model answered, but nothing it said about what the area does could be checked."""


@dataclass(frozen=True)
class Written:
    what: list[Sentence]
    why: Why
    after: list[Sentence]
    edit: list[EditPoint]


def _problem(conn: sqlite3.Connection, inp: AreaInput, c: Citation, code_only: bool) -> str | None:
    if (extra := inp.extras.get(c.unit_id)) is not None:
        if code_only:
            return f"{c.unit_id} is not this area's changed code or documents: cite one of its units"
        return quote_problem(extra.text, c.quote, c.unit_id)
    if c.unit_id not in inp.units:
        return f"unit {c.unit_id!r} is not one of the units shown for this area"
    return citation_problem(conn, c)


def _cited_problems(conn: sqlite3.Connection, inp: AreaInput, name: str, sentences: list[Cited]) -> list[str]:
    out: list[str] = []
    for i, s in enumerate(sentences, 1):
        if not s.citations:
            out.append(f"{name} sentence {i} has no citation")
        out += [f"{name} sentence {i}: {p}" for c in s.citations if (p := _problem(conn, inp, c, True))]
    return out


def _why_problems(conn: sqlite3.Connection, inp: AreaInput, why: WhyOut) -> list[str]:
    if why.source == "guess":
        return []
    if why.citation is None:
        return [f"why: its source is {why.source!r} but it has no citation: cite it, or call it a guess"]
    problem = _problem(conn, inp, why.citation, False)
    return [f"why: {problem}"] if problem else []


def _edit_problems(conn: sqlite3.Connection, inp: AreaInput, edits: list[EditOut]) -> list[str]:
    return [
        f"edit {i} ({e.label}): {p}"
        for i, e in enumerate(edits, 1)
        if (p := _problem(conn, inp, e.citation, True))
    ]


def problems(conn: sqlite3.Connection, inp: AreaInput, out: AreaOut) -> list[str]:
    return [
        *_cited_problems(conn, inp, "what", out.what),
        *_why_problems(conn, inp, out.why),
        *_cited_problems(conn, inp, "after", out.after),
        *_edit_problems(conn, inp, out.edit),
    ]


def _offset(body: str, quote: str) -> int:
    """Lines between the start of `body` and the first word of `quote` in it."""
    lead = len(quote) - len(quote.lstrip())
    return body[: body.index(quote) + lead].count("\n")


def _place(conn: sqlite3.Connection, c: Citation) -> Place:
    """Where a checked quote sits. Removed lines exist in no file a reader could open at a line."""
    row = node_by_key(conn, c.unit_id)
    assert row is not None
    if json.loads(row["attrs"] or "{}").get("side") == "old":
        return Place(path=str(row["path"]))
    return Place(path=str(row["path"]), line=int(row["start_line"]) + _offset(row["body"] or "", c.quote))


def _sentences(conn: sqlite3.Connection, inp: AreaInput, sentences: list[Cited]) -> list[Sentence]:
    out: list[Sentence] = []
    for s in sentences:
        good = [c for c in s.citations if _problem(conn, inp, c, True) is None]
        if good:
            places = list(dict.fromkeys(_place(conn, c) for c in good))
            out.append(Sentence(text=s.text, places=places))
    return out[:_SENTENCES]


def _is_comment(conn: sqlite3.Connection, c: Citation) -> bool:
    """Whether the quote starts on a comment line or inside a docstring."""
    row = node_by_key(conn, c.unit_id)
    body: str = (row["body"] if row is not None else "") or ""
    before = body[: body.index(c.quote)]
    if before.count('"""') % 2 or before.count("'''") % 2:
        return True
    return bool(_COMMENT.search(body.split("\n")[_offset(body, c.quote)]))


def _sentence_around(text: str, quote: str) -> str:
    """The whole sentence a quote sits in. The model often quotes one line of a wrapped message, and the
    reader would see it stop mid-thought."""
    at = text.index(quote)
    end = at + len(quote)
    breaks = list(_BREAK.finditer(text))
    start = max((b.end() for b in breaks if b.end() <= at), default=0)
    stop = min((b.start() for b in breaks if b.start() >= end), default=len(text))
    whole = " ".join(_MARKER.sub("", text[start:stop]).split())
    return whole if len(whole) <= _QUOTE_CHARS else quote


def _extra_source(extra: Extra, quote: str) -> Source:
    words = _sentence_around(extra.text, quote)
    if extra.place is None or extra.place.line is None:
        return Source(kind=extra.kind, label=extra.label, quote=words)
    place = Place(path=extra.place.path, line=extra.place.line + _offset(extra.text, quote))
    return Source(
        kind=extra.kind, label=f"{extra.label} at {place.path}:{place.line}", quote=words, place=place
    )


def _source(conn: sqlite3.Connection, inp: AreaInput, c: Citation) -> Source:
    if (extra := inp.extras.get(c.unit_id)) is not None:
        return _extra_source(extra, c.quote)
    place = _place(conn, c)
    where = place.path if place.line is None else f"{place.path}:{place.line}"
    if file_role(place.path) == "docs":
        row = node_by_key(conn, c.unit_id)
        words = _sentence_around(row["body"] or "", c.quote) if row is not None else c.quote
        return Source(kind="document", label=f"{doc_word(place.path)} at {where}", quote=words, place=place)
    kind = "comment" if _is_comment(conn, c) else "code"
    return Source(kind=kind, label=f"{kind} at {where}", quote=c.quote, place=place)


def _why(conn: sqlite3.Connection, inp: AreaInput, why: WhyOut) -> Why:
    """A guess unless its quote holds. The prompt has a guess start with "Probably"; one that does and
    cites something anyway is still a guess, not that source's reason."""
    c = why.citation
    guessed = why.source == "guess" or why.text.startswith("Probably")
    if guessed or c is None or _problem(conn, inp, c, False) is not None:
        return Why(text=why.text)
    return Why(text=why.text, source=_source(conn, inp, c))


def _edits(conn: sqlite3.Connection, inp: AreaInput, edits: list[EditOut]) -> list[EditPoint]:
    good = [e for e in edits if _problem(conn, inp, e.citation, True) is None]
    points = [EditPoint(label=e.label, place=_place(conn, e.citation)) for e in good]
    return [p for p in points if p.place.line is not None][:_EDITS]


def write_area(
    caller: Caller, conn: sqlite3.Connection, inp: AreaInput, give_up: tuple[type[BaseException], ...] = ()
) -> Written:
    """`give_up` are the errors that end the repair early (the cost limit): what the first answer got
    right is then kept."""
    out = caller.ask(STAGE, inp.request, AreaOut)
    if found := problems(conn, inp, out):
        with contextlib.suppress(*give_up):
            out = caller.ask(
                STAGE, repair_request(inp.request, out.model_dump_json(), found, "answer"), AreaOut
            )
    what = _sentences(conn, inp, out.what)
    if not what:
        raise UnwrittenError("no sentence about what it does passed the citation check")
    return Written(
        what, _why(conn, inp, out.why), _sentences(conn, inp, out.after), _edits(conn, inp, out.edit)
    )
