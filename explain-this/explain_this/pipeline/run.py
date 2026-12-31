"""`explain-this run`: adapt → concept map → plan → steps in parallel (write, verify, review) →
questions → whole-lesson verify (a failing question is dropped, not the lesson) → build. Every answer is
cached, so a rerun after a stop repeats only the calls that never finished."""

import json
import re
import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path

from explain_this.adapters.code import CodeAdapter
from explain_this.build_lesson import build
from explain_this.config import Config
from explain_this.cost import Shown
from explain_this.engine import BudgetSpentError, Run
from explain_this.llm import Caller, CallLog, ModelError, prompt_hashes
from explain_this.models import (
    AreaRef,
    Concept,
    ConceptMap,
    EarlierRef,
    GlossaryEntry,
    Lesson,
    Step,
)
from explain_this.paths import project_dir
from explain_this.pipeline.big_picture import overview_job, write_big_picture
from explain_this.pipeline.concepts import change_units, map_concepts
from explain_this.pipeline.fix import review_and_fix
from explain_this.pipeline.focus import EDITED, Focus, fingerprint
from explain_this.pipeline.glossary import write_glossary
from explain_this.pipeline.intake import GOAL_TEXT, Intake, Scope, change_line, change_text
from explain_this.pipeline.plan_order import Plan, plan_lesson, uncovered_note, without_edges
from explain_this.pipeline.questions import QuestionsOut, write_questions
from explain_this.pipeline.write_step import StepJob, StepOutcome, step_jobs, write_step
from explain_this.store.db import open_store
from explain_this.verify import Report, VerifyContext, verify

_QUESTION = re.compile(r"^(pre_questions|questions)\[(\d+)\]")


class RunFailedError(RuntimeError):
    pass


class NothingToExplainError(RuntimeError):
    """The change has no readable changed lines (binary, too large, not UTF-8, secret-like), or its area's
    changed lines are no longer there."""


@dataclass(frozen=True)
class RunJob:
    intake: Intake
    store: Path
    lesson_id: int
    caller: Caller
    cfg: Config
    focus: Focus | None = None  # None: a lesson on the whole change

    def taught(self) -> list[Concept]:
        return self.focus.taught() if self.focus else []

    def taught_in(self) -> dict[str, str]:
        return {c: lesson.title for c, lesson in self.focus.taught_by().items()} if self.focus else {}


@dataclass(frozen=True)
class StepTask:
    run: RunJob
    job: StepJob


@dataclass(frozen=True)
class QuestionsTask:
    run: RunJob
    steps: list[Step]
    concepts: ConceptMap


@dataclass(frozen=True)
class OverviewTask:
    run: RunJob
    job: StepJob
    steps: list[Step]


@dataclass(frozen=True)
class GlossaryTask:
    run: RunJob
    steps: list[Step]
    concepts: ConceptMap
    unclear: list[str]


@dataclass
class Drafted:
    concepts: ConceptMap
    plan: Plan
    outcomes: list[StepOutcome]
    questions: QuestionsOut
    notes: list[str] = field(default_factory=list[str])
    keys: list[str] = field(default_factory=list[str])  # the steps' and questions' cache keys
    overview: Step | None = None  # the big picture, shown first (absent if it failed review)
    glossary: list[GlossaryEntry] = field(default_factory=list[GlossaryEntry])


def _overview(task: OverviewTask) -> StepOutcome:
    run = task.run
    budget = run.cfg.pipeline.step_budget_tokens
    with run.caller.tracking() as keys:
        try:
            outcome = write_big_picture(run.caller, run.store, task.job, task.steps, budget)
            if outcome.step is not None:
                outcome = review_and_fix(run.caller, run.store, task.job, outcome, novice=False)
        except ModelError as exc:  # additive: the lesson goes on without it
            outcome = StepOutcome(task.job.planned, None, "", error=f"the model could not write it: {exc}")
    outcome.keys = keys
    if outcome.step is None:
        run.caller.forget(keys)
    return outcome


def _glossary(task: GlossaryTask) -> tuple[list[GlossaryEntry], list[str], list[str]]:
    run = task.run
    with run.caller.tracking() as keys, closing(open_store(run.store)) as conn:
        entries, notes = write_glossary(
            run.caller,
            conn,
            run.intake.brief(),
            task.steps,
            task.concepts,
            task.unclear,
            run.cfg.pipeline.step_budget_tokens,
            run.taught_in(),
        )
    return entries, notes, keys


def find_concepts(run: RunJob, conn: sqlite3.Connection) -> tuple[ConceptMap, list[str]]:
    units = run.focus.units if run.focus else None
    return map_concepts(run.caller, conn, run.intake.brief(), run.cfg.pipeline, units, run.taught())


def plan_steps(run: RunJob, conn: sqlite3.Connection, found: ConceptMap) -> tuple[ConceptMap, Plan]:
    """The plan for the concepts found, and the concept map to write and verify against: those concepts and
    the ones earlier lessons taught, without the edges the plan cut."""
    new = found.by_id()
    known = [c for c in run.taught() if c.id not in new]
    plan = plan_lesson(conn, found, [c.id for c in known], run.focus.paths if run.focus else None)
    return ConceptMap(concepts=[*known, *without_edges(found, plan.cut_edges).concepts]), plan


def _concepts(run: RunJob) -> tuple[ConceptMap, list[str]]:
    with run.caller.tracking() as keys, closing(open_store(run.store)) as conn:
        cmap, notes = find_concepts(run, conn)
    if not cmap.concepts:
        run.caller.forget(keys)  # a rerun asks again
    return cmap, notes


def _write(task: StepTask) -> StepOutcome:
    run = task.run
    with run.caller.tracking() as keys:
        outcome = write_step(run.caller, run.store, task.job, run.cfg.pipeline.step_budget_tokens)
        if outcome.step is not None:
            outcome = review_and_fix(run.caller, run.store, task.job, outcome)
    outcome.keys = keys
    if outcome.step is None:
        run.caller.forget(keys)  # a rerun rewrites this step; the other steps stay cached
    return outcome


def _questions(task: QuestionsTask) -> tuple[QuestionsOut, list[str], list[str]]:
    run = task.run
    with run.caller.tracking() as keys, closing(open_store(run.store)) as conn:
        out, notes = write_questions(
            run.caller,
            conn,
            run.intake.brief(),
            task.steps,
            task.concepts,
            run.cfg.pipeline.step_budget_tokens,
        )
    return out, notes, keys


def _written(outcomes: list[StepOutcome]) -> list[Step]:
    """Every step, or the run fails: a lesson with a gap is worse than a rerun."""
    if failed := [o for o in outcomes if o.step is None]:
        raise RunFailedError("; ".join(f"step {o.planned.id} ({o.planned.title}): {o.error}" for o in failed))
    return [o.step for o in outcomes if o.step is not None]


def draft_lesson(work: Run, asked: RunJob) -> Drafted:
    run = replace(asked, caller=work.limited(asked.caller))
    [(found, notes)] = work.each(_concepts, [run])
    if not found.concepts:
        raise RunFailedError("the model found no concept it could cite in this change")
    with closing(open_store(run.store)) as conn:
        cmap, plan = plan_steps(run, conn, found)
        if left_out := uncovered_note(conn, plan):
            notes = [*notes, left_out]
    jobs = step_jobs(plan, cmap, run.intake.brief(), run.lesson_id)
    outcomes = work.each(_write, [StepTask(run, j) for j in jobs])
    steps = _written(outcomes)
    big = overview_job(plan, cmap, run.intake.brief(), run.lesson_id)
    ov = work.start(_overview, OverviewTask(run, big, steps))
    qs = work.start(_questions, QuestionsTask(run, steps, cmap))
    gl = work.start(_glossary, GlossaryTask(run, steps, cmap, [t for o in outcomes for t in o.unclear]))
    work.wait(ov, qs, gl)
    overview, (questions, qnotes, qkeys), (glossary, gnotes, gkeys) = ov.result(), qs.result(), gl.result()
    if overview.step is None:  # additive: the lesson still teaches without it
        qnotes = [*qnotes, f"big picture left out: {overview.error}"]
    keys = [k for o in outcomes for k in o.keys] + qkeys + overview.keys + gkeys
    notes = notes + qnotes + overview.notes + gnotes
    return Drafted(cmap, plan, outcomes, questions, notes, keys, overview=overview.step, glossary=glossary)


def _builds_on(focus: Focus, d: Drafted) -> list[EarlierRef]:
    """The earlier lessons whose ideas a step uses, each with those ideas by name."""
    used = {c for s in d.plan.steps for c in s.uses}.intersection(d.plan.known)
    by_id, taught_by = d.concepts.by_id(), focus.taught_by()
    ideas = {
        e.slug: [by_id[c].name for c in d.plan.known if c in used and taught_by[c] == e]
        for e in focus.earlier
    }
    return [
        EarlierRef(slug=e.slug, title=e.title, ideas=ideas[e.slug]) for e in focus.earlier if ideas[e.slug]
    ]


def _about_area(focus: Focus | None, d: Drafted) -> dict[str, object]:
    if focus is None:
        return {}
    area = AreaRef(map=focus.map_slug, id=focus.area_id, title=focus.title)
    return {"area": area, "builds_on": _builds_on(focus, d)}


def assemble(intake: Intake, scope: Scope, d: Drafted, focus: Focus | None = None) -> Lesson:
    steps = ([d.overview] if d.overview else []) + [o.step for o in d.outcomes if o.step is not None]
    q = d.questions
    return Lesson.model_validate(
        {
            "meta": {
                "title": q.title,
                "source_type": "code",
                "sources": [{"path": p, "rev": scope.head} for p in scope.files],
                "created": date.today().isoformat(),
                "goal": GOAL_TEXT[intake.goal],
                "familiarity": intake.familiarity,
                "minutes": intake.minutes,
                "change": change_line(scope),
                **_about_area(focus, d),
            },
            "overview": {"summary": q.overview, "step_titles": [s.title for s in steps]},
            "known_concepts": d.plan.known,
            "pre_questions": [x.model_dump(mode="json") for x in q.pre_questions],
            "steps": [s.model_dump(mode="json") for s in steps],
            "questions": [x.model_dump(mode="json") for x in q.questions],
            "open_questions": [],
            "summary": q.summary,
            "glossary": [g.model_dump(mode="json") for g in d.glossary],
        }
    )


def _failing_questions(report: Report) -> dict[tuple[str, int], str]:
    bad: dict[tuple[str, int], str] = {}
    for f in report.findings:
        m = _QUESTION.match(f.where)
        if f.severity == "error" and m:
            bad.setdefault((m.group(1), int(m.group(2))), f"{f.rule}: {f.message}")
    return bad


def _without(lesson: Lesson, bad: set[tuple[str, int]]) -> Lesson:
    pre = [q for i, q in enumerate(lesson.pre_questions) if ("pre_questions", i) not in bad]
    post = [q for i, q in enumerate(lesson.questions) if ("questions", i) not in bad]
    return lesson.model_copy(update={"pre_questions": pre, "questions": post})


def finalize(
    conn: sqlite3.Connection, repo: Path, lesson: Lesson, cmap: ConceptMap, cfg: Config
) -> tuple[Lesson, list[str]]:
    """Verify the whole lesson, checks included. A failing question is dropped; anything else fails
    the run."""
    notes: list[str] = []
    while True:
        report = verify(
            lesson, VerifyContext(store=conn, concepts=cmap, repo=repo, runner_overrides=cfg.runners)
        )
        bad = _failing_questions(report)
        if not bad:
            break
        for (name, i), why in sorted(bad.items()):
            qid = (lesson.pre_questions if name == "pre_questions" else lesson.questions)[i].id
            notes.append(f"dropped {name}[{i}] ({qid}): {why}")
        lesson = _without(lesson, set(bad))
    if not report.passed:
        errors = [f"{f.rule} {f.where}: {f.message}" for f in report.findings if f.severity == "error"]
        raise RunFailedError("lesson failed verification: " + "; ".join(errors))
    return lesson, notes


def ensure_lesson(conn: sqlite3.Connection, slug: str) -> int:
    row = conn.execute(
        "INSERT INTO lessons(slug, kind, created_at) VALUES (?, 'code', ?) "
        "ON CONFLICT(slug) DO UPDATE SET kind = excluded.kind RETURNING id",
        (slug, datetime.now(UTC).isoformat()),
    ).fetchone()
    return int(row[0])


def _write_work(work: Path, d: Drafted) -> None:
    (work / "steps").mkdir(parents=True, exist_ok=True)
    (work / "concepts.json").write_text(d.concepts.model_dump_json(indent=2))
    (work / "plan.json").write_text(json.dumps(d.plan.to_dict(), indent=2))
    for i, o in enumerate(d.outcomes, 1):
        body = {
            "step": o.step.model_dump(mode="json") if o.step else None,
            "notes": o.notes,
            "error": o.error,
        }
        (work / "steps" / f"{i:02}.json").write_text(json.dumps(body, indent=2))
    (work / "questions.json").write_text(d.questions.model_dump_json(indent=2))


def usage_line(log: CallLog) -> str:
    t = log.totals()
    return (
        f"model: {t.calls} calls ({t.cached} cached), "
        f"{t.input_tokens:,} tokens in / {t.output_tokens:,} out, "
        f"${t.cost_usd:.2f} (notional on a Claude subscription)"
    )


def _still_indexed(store: Path, focus: Focus) -> bool:
    """Whether the change just read still holds the code the focus was worked out from."""
    with closing(open_store(store)) as conn:
        return fingerprint(change_units(conn), focus.paths) == focus.key


def run_lesson(
    intake: Intake,
    scope: Scope,
    caller: Caller,
    cfg: Config,
    out: Callable[[str], None] = print,
    focus: Focus | None = None,
    stop: threading.Event | None = None,
    shown: Shown | None = None,
) -> Path:
    """Write, verify and build one lesson: on the whole change, or with a `focus` on one area of its map.
    Setting `stop` starts no further model call and ends the run with RunStopped. `shown` is the most the
    reader was told it takes, when they were told."""
    if not intake.change:  # every writer is told what the change is and what kind of files it touches
        intake = replace(intake, change=change_text(scope))
    with closing(open_store(caller.store_path)) as conn:
        adapted = CodeAdapter(intake.repo, intake.rev_range).load(str(intake.repo), conn)
        lesson_id = ensure_lesson(conn, intake.slug)
    out(f"adapt: {len(adapted.hunks)} hunk(s) in {len(adapted.files)} file(s)")
    if not adapted.hunks:
        raise NothingToExplainError("nothing to explain: no readable changed lines in this change")
    if focus is not None and not _still_indexed(caller.store_path, focus):
        raise NothingToExplainError(EDITED)
    work = project_dir(intake.repo) / "lessons" / intake.slug / "work"
    work.mkdir(parents=True, exist_ok=True)
    try:
        with Run(cfg.pipeline.max_cost_usd, cfg.pipeline.concurrency, stop, shown) as limits:
            drafted = draft_lesson(limits, RunJob(intake, caller.store_path, lesson_id, caller, cfg, focus))
    except BudgetSpentError as exc:
        spent = caller.log.totals().cost_usd
        raise RunFailedError(f"{exc}, with ${spent:.2f} spent") from exc
    finally:
        (work / "usage.json").write_text(json.dumps(caller.log.to_dict(), indent=2))
    _write_work(work, drafted)
    new = len(drafted.concepts.concepts) - len(drafted.plan.known)
    out(f"concepts: {new}, steps: {len(drafted.outcomes)}, questions: {len(drafted.questions.questions)}")
    with closing(open_store(caller.store_path)) as conn:
        try:
            lesson, notes = finalize(
                conn, intake.repo, assemble(intake, scope, drafted, focus), drafted.concepts, cfg
            )
        except RunFailedError:
            caller.forget(drafted.keys)  # a rerun rewrites the steps and questions (the concept map stays)
            raise
        (work / "lesson.json").write_text(lesson.model_dump_json(indent=2))
        folder = build(
            conn,
            intake.repo,
            lesson.model_dump(mode="json"),
            drafted.concepts,
            intake.slug,
            runner_overrides=cfg.runners,
        )
        conn.execute(
            "UPDATE lessons SET prompt_hashes = ?, models = ? WHERE slug = ?",
            (json.dumps(prompt_hashes()), json.dumps(caller.log.models()), intake.slug),
        )
    for note in [*drafted.notes, *(n for o in drafted.outcomes for n in o.notes), *notes]:
        out(f"note: {note}")
    out(usage_line(caller.log))
    return folder
