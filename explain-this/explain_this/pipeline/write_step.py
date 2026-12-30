"""Stage 4, write step, and the per-step half of stage 5, verify: retrieve, ask, check every
citation and word, retry once with the exact problems, then drop what still fails."""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from explain_this.llm import Caller, repair_request
from explain_this.models import Claim, Concept, ConceptMap, Segment, Step
from explain_this.pipeline.intake import Brief
from explain_this.pipeline.plan_order import Plan, PlannedStep
from explain_this.retrieval import Selection, StepQuery, record_step_context, render_context, select_units
from explain_this.store.db import open_store
from explain_this.verify.core_rules import citation_problem, mentions

STAGE = "write_step"
_BAD_CONFIDENCE = ("verified_by_run", "background", "not_found")


class StepDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1)
    subgoal_label: str = Field(min_length=1)
    segments: list[Segment] = Field(min_length=1)
    key_terms: list[str]
    claims: list[Claim]
    summary: str = Field(min_length=1)


@dataclass(frozen=True)
class StepJob:
    brief: Brief
    planned: PlannedStep
    earlier: list[PlannedStep]
    concepts: ConceptMap
    later_terms: list[str]
    lesson_id: int
    ord: int
    known: frozenset[str] = frozenset()  # concepts an earlier lesson on this change taught


@dataclass
class StepOutcome:
    planned: PlannedStep
    step: Step | None
    context: str
    notes: list[str] = field(default_factory=list[str])
    error: str | None = None
    keys: list[str] = field(default_factory=list[str])  # cache keys behind this step (forgotten on failure)
    request: str = ""  # the first request: a rewrite repeats it with the review notes
    novice_flags: int = 0  # novice flags left after the rewrite (warnings; counted by make eval)
    # every term the novice flagged: the glossary defines them
    unclear: list[str] = field(default_factory=list[str])
    stage: str = STAGE  # the stage that wrote it; a rewrite asks the same one


def _terms(cmap: ConceptMap, ids: list[str]) -> list[str]:
    by_id = cmap.by_id()
    return [t for c in ids for t in by_id[c].surface_terms]


def step_jobs(plan: Plan, cmap: ConceptMap, brief: Brief, lesson_id: int) -> list[StepJob]:
    """One job per planned step. Steps are written in parallel, so each is told the later steps' terms."""
    jobs: list[StepJob] = []
    for i, p in enumerate(plan.steps):
        # Terms a concept taught by now also uses are fine (the verifier's surface_terms rule agrees).
        taught = [*plan.known, *(c for q in plan.steps[: i + 1] for c in q.introduces)]
        own = {t.lower() for t in _terms(cmap, taught)}
        later = _terms(cmap, [c for q in plan.steps[i + 1 :] for c in q.introduces])
        jobs.append(
            StepJob(
                brief,
                p,
                plan.steps[:i],
                cmap,
                [t for t in later if t.lower() not in own],
                lesson_id,
                i,
                frozenset(plan.known),
            )
        )
    return jobs


def to_step(draft: StepDraft, planned: PlannedStep) -> Step:
    return Step(
        id=planned.id,
        title=draft.title,
        subgoal_label=draft.subgoal_label,
        introduces=planned.introduces,
        uses=planned.uses,
        segments=draft.segments,
        key_terms=draft.key_terms,
        claims=draft.claims,
        summary=draft.summary,
    )


def as_draft(step: Step) -> StepDraft:
    """A step as the writer returned it, so a rewrite shows the writer its own answer."""
    return StepDraft(
        title=step.title,
        subgoal_label=step.subgoal_label,
        segments=step.segments,
        key_terms=step.key_terms,
        claims=step.claims,
        summary=step.summary,
    )


def _segment_problems(conn: sqlite3.Connection, s: Segment, avoid: list[str]) -> list[str]:
    out = [p for c in s.target if (p := citation_problem(conn, c)) is not None]
    if hits := mentions(s.text, avoid):
        out.append(f"uses {', '.join(hits)} before the step that introduces it")
    return out


def _claim_problems(conn: sqlite3.Connection, cl: Claim) -> list[str]:
    out = [p for c in cl.citations if (p := citation_problem(conn, c)) is not None]
    if cl.confidence in _BAD_CONFIDENCE:
        out.append(f"confidence {cl.confidence!r} isn't allowed here; use checked_against_source or inferred")
    if not cl.citations:
        out.append("claim has no citation")
    return out


def step_problems(conn: sqlite3.Connection, step: Step, avoid: list[str]) -> list[str]:
    out = [
        f"sentence {j}: {p}"
        for j, s in enumerate(step.segments, 1)
        for p in _segment_problems(conn, s, avoid)
    ]
    out += [f"claim {j}: {p}" for j, cl in enumerate(step.claims, 1) for p in _claim_problems(conn, cl)]
    if hits := mentions(" ".join(step.key_terms), avoid):
        out.append(f"key_terms: uses {', '.join(hits)} before the step that introduces it")
    return out


def drop_failing(conn: sqlite3.Connection, step: Step, avoid: list[str]) -> tuple[Step | None, list[str]]:
    notes: list[str] = []
    segments: list[Segment] = []
    for j, s in enumerate(step.segments, 1):
        if problems := _segment_problems(conn, s, avoid):
            notes.append(f"{step.id}: dropped sentence {j}: {problems[0]}")
        else:
            segments.append(s)
    claims: list[Claim] = []
    for j, cl in enumerate(step.claims, 1):
        if problems := _claim_problems(conn, cl):
            notes.append(f"{step.id}: dropped claim {j}: {problems[0]}")
        else:
            claims.append(cl)
    if not segments:
        return None, notes
    key_terms = [t for t in step.key_terms if not mentions(t, avoid)]
    return step.model_copy(update={"segments": segments, "claims": claims, "key_terms": key_terms}), notes


# Said where the writer reads what a step builds on: the learner may need reminding of it.
_ELSEWHERE = " [taught in an earlier lesson, not in this one: say in a few words what it is]"


def _line(c: Concept) -> str:
    return f"- {c.name} ({c.id}): {c.definition}"


def render_job(job: StepJob, context: str) -> str:
    by_id = job.concepts.by_id()
    earlier = [f"- {p.id} {p.title}: {by_id[p.concept_id].definition}" for p in job.earlier]
    uses = [_line(by_id[c]) + (_ELSEWHERE if c in job.known else "") for c in job.planned.uses]
    return "\n".join(
        [
            job.brief.render(),
            "# Lesson so far (earlier steps; the learner has seen these)",
            *(earlier or ["- (this is the first step)"]),
            "\n# This step",
            f"Step {job.planned.id}: {job.planned.title}",
            "Introduces:",
            *(_line(by_id[c]) for c in job.planned.introduces),
            "Builds on:",
            *(uses or ["- (nothing earlier)"]),
            "\n# Words to avoid (later steps introduce them)",
            ", ".join(job.later_terms) or "(none)",
            "\n# Source units (cite only these unit ids; quote exactly)",
            context,
        ]
    )


def _query(job: StepJob) -> StepQuery:
    by_id = job.concepts.by_id()
    involved = [by_id[c] for c in [*job.planned.introduces, *job.planned.uses]]
    return StepQuery(
        step_id=job.planned.id,
        goal=job.planned.goal,
        target_keys=job.planned.target_keys,
        concept_terms=[t for c in involved for t in (c.name, *c.surface_terms)],
        definition_keys=[ci.unit_id for u in job.planned.uses for ci in by_id[u].citations],
    )


def record_step(conn: sqlite3.Connection, job: StepJob, sel: Selection, status: str) -> None:
    conn.execute("BEGIN IMMEDIATE")  # parallel writers wait on busy_timeout instead of failing
    try:
        conn.execute(
            "DELETE FROM lesson_steps WHERE lesson_id = ? AND step_key = ?", (job.lesson_id, job.planned.id)
        )
        cur = conn.execute(
            "INSERT INTO lesson_steps(lesson_id, ord, step_key, goal, target_ids, status) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                job.lesson_id,
                job.ord,
                job.planned.id,
                job.planned.goal,
                json.dumps(job.planned.target_keys),
                status,
            ),
        )
        assert cur.lastrowid is not None
        record_step_context(conn, cur.lastrowid, sel)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def write_step(caller: Caller, store: Path, job: StepJob, budget: int) -> StepOutcome:
    with closing(open_store(store)) as conn:
        sel = select_units(conn, _query(job), budget_tokens=budget)
        context = render_context(conn, sel)
        user = render_job(job, context)
        draft = caller.ask(STAGE, user, StepDraft)
        problems = step_problems(conn, to_step(draft, job.planned), job.later_terms)
        if problems:
            fix = repair_request(user, draft.model_dump_json(), problems, "step")
            draft = caller.ask(STAGE, fix, StepDraft)
        step, notes = drop_failing(conn, to_step(draft, job.planned), job.later_terms)
        if not caller.cache_only:  # a peek at what is left to ask writes nothing
            record_step(conn, job, sel, "written" if step else "failed")
    if step is None:
        return StepOutcome(
            job.planned, None, context, notes, "every sentence failed verification", request=user
        )
    return StepOutcome(job.planned, step, context, notes, request=user)
