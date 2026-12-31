"""The lesson's glossary: taught concepts (their cited definitions), plus terms the learner may not know,
defined from the code (cited) or as general knowledge (labelled so). Candidates are the steps' key terms
and every term the novice pass flagged."""

import re
import sqlite3

from pydantic import BaseModel, ConfigDict, Field

from explain_this.llm import Caller, ModelError
from explain_this.models import Citation, ConceptMap, GlossaryEntry, Step
from explain_this.pipeline.intake import Brief
from explain_this.pipeline.questions import cited_units
from explain_this.pipeline.review import STAGE as REVIEW
from explain_this.pipeline.review import ReviewItem, ReviewOut
from explain_this.verify.core_rules import citation_problem

STAGE = "glossary"


class TermOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    term: str = Field(min_length=1)
    definition: str = Field(min_length=1)
    citations: list[Citation] = []


class GlossaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terms: list[TermOut] = Field(max_length=15)


def concept_entries(
    cmap: ConceptMap, ids: list[str], taught_in: dict[str, str] | None = None
) -> list[GlossaryEntry]:
    """`taught_in`: concept id to the title of the earlier lesson that taught it, when this one did not."""
    by_id = cmap.by_id()
    elsewhere = taught_in or {}
    return [
        GlossaryEntry(
            term=c.name,
            aliases=[t for t in c.surface_terms if t.lower() != c.name.lower()],
            definition=c.definition,
            source="concept",
            concept_id=c.id,
            citations=c.citations,
            taught_in=elsewhere.get(c.id, ""),
        )
        for c in (by_id[i] for i in dict.fromkeys(ids) if i in by_id)
    ]


def _names(entries: list[GlossaryEntry]) -> set[str]:
    return {n.lower() for e in entries for n in (e.term, *e.aliases)}


def render_request(
    brief: Brief, steps: list[Step], defined: list[GlossaryEntry], candidates: list[str], units: str
) -> str:
    lines = [brief.render(), "# Lesson sentences"]
    for s in steps:
        lines += [f"## {s.title}", *(f"- {g.text}" for g in s.segments)]
    lines += ["\n# Already defined (don't repeat)", *(f"- {e.term}" for e in defined)]
    lines += [
        "\n# Terms to define if the learner may not know them",
        ", ".join(candidates) or "(none suggested)",
    ]
    lines += ["\n# Source units (cite only these unit ids; quote exactly)", units]
    return "\n".join(lines)


def _candidates(steps: list[Step], unclear: list[str], known: set[str]) -> list[str]:
    """The steps' key terms and every term the novice flagged, minus what is already defined."""
    terms = dict.fromkeys([*(t for s in steps for t in s.key_terms), *unclear])
    return [t for t in terms if t.lower() not in known]


_IDENTIFIER = re.compile(r"[_.()]|[a-z][A-Z]")


def _names_code(term: str, steps: list[Step]) -> bool:
    """An identifier, or a word the lesson writes as code: its meaning is a fact about this code."""
    return bool(_IDENTIFIER.search(term)) or any(f"`{term}`" in g.text for s in steps for g in s.segments)


def _problem(conn: sqlite3.Connection, t: TermOut, steps: list[Step]) -> str | None:
    """Why a term can't be shown. A bad citation, or a name from this code with no citation (it would be a
    made-up fact labelled as general knowledge)."""
    if bad := [p for c in t.citations if (p := citation_problem(conn, c)) is not None]:
        return bad[0]
    if not t.citations and _names_code(t.term, steps):
        return "names this code but cites nothing"
    return None


def _screen(
    conn: sqlite3.Connection, terms: list[TermOut], known: set[str], steps: list[Step]
) -> tuple[list[TermOut], list[str]]:
    kept: list[TermOut] = []
    notes: list[str] = []
    for t in terms:
        if t.term.lower() in known:
            continue
        if (p := _problem(conn, t, steps)) is not None:
            notes.append(f"glossary: dropped {t.term!r}: {p}")
            continue
        kept.append(t)
        known.add(t.term.lower())
    return kept, notes


def render_judge(cited: list[TermOut], units: str) -> str:
    lines = ["# Glossary definitions to check (each claims what its cited code shows)"]
    for j, t in enumerate(cited, 1):
        lines += [
            f"claim {j}: {t.term}: {t.definition}",
            *(f"    cites {c.unit_id}: {c.quote}" for c in t.citations),
        ]
    return "\n".join([*lines, "\n# Source units", units])


def _verdict(v: ReviewItem | None) -> str | None:
    """Why a judged definition can't be shown, or None when the reviewer found it supported."""
    if v is None:
        return "not reviewed"
    return None if v.verdict == "supported" else f"{v.verdict}: {v.note}"


def _judge(caller: Caller, terms: list[TermOut], units: str) -> tuple[list[TermOut], list[str]]:
    """A definition from the code is reviewed like a claim: only `supported` ones are shown (fail closed)."""
    cited = [t for t in terms if t.citations]
    if not cited:
        return terms, []
    items = {i.item: i for i in caller.ask(REVIEW, render_judge(cited, units), ReviewOut).items}
    why = {t.term: _verdict(items.get(f"claim {j}")) for j, t in enumerate(cited, 1)}
    notes = [f"glossary: dropped {term!r}: {w}" for term, w in why.items() if w is not None]
    return [t for t in terms if why.get(t.term) is None], notes


def _entry(t: TermOut) -> GlossaryEntry:
    source = "code" if t.citations else "general"
    return GlossaryEntry(term=t.term, definition=t.definition, source=source, citations=t.citations)


def write_glossary(
    caller: Caller,
    conn: sqlite3.Connection,
    brief: Brief,
    steps: list[Step],
    cmap: ConceptMap,
    unclear: list[str],
    budget: int,
    taught_in: dict[str, str] | None = None,
) -> tuple[list[GlossaryEntry], list[str]]:
    """Taught concepts always, with the ones this lesson uses from earlier lessons; the model's terms when it
    can write and back them. The glossary is additive: a model error leaves only the taught concepts, with a
    note."""
    entries = concept_entries(cmap, [c for s in steps for c in (*s.introduces, *s.uses)], taught_in)
    known = _names(entries)
    units = cited_units(conn, steps, budget)
    user = render_request(brief, steps, entries, _candidates(steps, unclear, known), units)
    try:
        terms, notes = _screen(conn, caller.ask(STAGE, user, GlossaryOut).terms, known, steps)
        terms, judged = _judge(caller, terms, units)
    except ModelError as exc:
        return entries, [f"glossary: only the taught concepts: {exc}"]
    return entries + [_entry(t) for t in terms], notes + judged
