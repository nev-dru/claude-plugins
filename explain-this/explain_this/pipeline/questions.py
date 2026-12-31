"""Stage 6, questions: retrieval questions and pre-questions, plus the lesson's title,
overview and summary, from the written steps and their cited code. Checks run later, on the whole lesson."""

import sqlite3

from pydantic import BaseModel, ConfigDict, Field, model_validator

from explain_this.llm import Caller, repair_request
from explain_this.models import ConceptMap, Question, Step, question_citations, step_citations
from explain_this.pipeline.intake import Brief
from explain_this.store.queries import node_by_key
from explain_this.tokens import estimate
from explain_this.verify.core_rules import citation_problem

STAGE = "questions"


class QuestionsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1)
    overview: str = Field(min_length=1)
    summary: list[str] = Field(min_length=1, max_length=5)
    pre_questions: list[Question] = Field(min_length=1, max_length=2)
    questions: list[Question] = Field(min_length=3, max_length=5)

    @model_validator(mode="after")
    def _unique_ids(self) -> "QuestionsOut":
        # Pre-questions are asked again after the lesson under their own id: a shared id mixes answers.
        ids = [q.id for q in (*self.pre_questions, *self.questions)]
        if repeated := sorted({i for i in ids if ids.count(i) > 1}):
            raise ValueError(
                f"repeated question id(s) {', '.join(repeated)}: every question needs its own id"
            )
        return self


def cited_units(conn: sqlite3.Connection, steps: list[Step], budget: int) -> str:
    keys = dict.fromkeys(c.unit_id for s in steps for _, c in step_citations(s.id, s))
    parts: list[str] = []
    used = 0
    for k in keys:
        row = node_by_key(conn, k)
        if row is None:
            continue
        text = f"### {k}\n{row['body'] or ''}"
        if parts and used + estimate(text) > budget:
            break
        parts.append(text)
        used += estimate(text)
    return "\n\n".join(parts)


def render_request(brief: Brief, steps: list[Step], cmap: ConceptMap, units: str) -> str:
    by_id = cmap.by_id()
    lines = [brief.render(), "# Steps the learner has seen"]
    for s in steps:
        lines.append(f"## {s.id} {s.title} (introduces {', '.join(s.introduces)})")
        lines += [f"- {seg.text}" for seg in s.segments]
        lines.append(f"Summary: {s.summary}")
    lines.append("\n# Concept ids you may test")
    lines += [f"- {cid}: {by_id[cid].name}" for s in steps for cid in s.introduces if cid in by_id]
    lines += ["\n# Cited source units (cite only these unit ids; quote exactly)", units]
    return "\n".join(lines)


def _problems(conn: sqlite3.Connection, q: Question, name: str) -> list[str]:
    return [p for _, c in question_citations(name, q) if (p := citation_problem(conn, c)) is not None]


def _all_problems(conn: sqlite3.Connection, out: QuestionsOut) -> list[str]:
    found: list[str] = []
    for name, qs in (("pre_questions", out.pre_questions), ("questions", out.questions)):
        found += [f"{name} {q.id}: {p}" for q in qs for p in _problems(conn, q, name)]
    return found


def _drop_uncited(conn: sqlite3.Connection, out: QuestionsOut) -> tuple[QuestionsOut, list[str]]:
    notes: list[str] = []

    def keep(name: str, q: Question) -> bool:
        bad = _problems(conn, q, name)
        if bad:
            notes.append(f"dropped {q.id}: {bad[0]}")
        return not bad

    pre = [q for q in out.pre_questions if keep("pre_questions", q)]
    post = [q for q in out.questions if keep("questions", q)]
    return out.model_copy(update={"pre_questions": pre, "questions": post}), notes


def write_questions(
    caller: Caller, conn: sqlite3.Connection, brief: Brief, steps: list[Step], cmap: ConceptMap, budget: int
) -> tuple[QuestionsOut, list[str]]:
    user = render_request(brief, steps, cmap, cited_units(conn, steps, budget))
    out = caller.ask(STAGE, user, QuestionsOut)
    if problems := _all_problems(conn, out):
        fix = repair_request(user, out.model_dump_json(), problems, "answer")
        out = caller.ask(STAGE, fix, QuestionsOut)
    return _drop_uncited(conn, out)
