"""The big-picture step. Written after the
other steps, so it can name the route; shown first. It names later concepts on purpose, so it skips the
words-to-avoid list and the novice pass, but its citations and review are the same as any step's."""

from contextlib import closing
from pathlib import Path

from explain_this.llm import Caller
from explain_this.models import ConceptMap, Step
from explain_this.pipeline.intake import Brief
from explain_this.pipeline.plan_order import Plan, PlannedStep
from explain_this.pipeline.questions import cited_units
from explain_this.pipeline.write_step import StepDraft, StepJob, StepOutcome, drop_failing
from explain_this.store.db import open_store

STAGE = "big_picture"
OVERVIEW_ID = "s0"


def overview_job(plan: Plan, cmap: ConceptMap, brief: Brief, lesson_id: int) -> StepJob:
    planned = PlannedStep(
        id=OVERVIEW_ID,
        concept_id="",
        title="The big picture",
        goal="see the whole change before the details",
        introduces=[],
        uses=[],
        target_keys=[k for s in plan.steps for k in s.target_keys[:1]],
    )
    return StepJob(brief, planned, [], cmap, [], lesson_id, -1)


def render_request(job: StepJob, steps: list[Step], units: str) -> str:
    by_id = job.concepts.by_id()

    def teaches(s: Step) -> str:
        return ", ".join(by_id[c].name for c in s.introduces if c in by_id)

    route = [f"- {s.id} {s.title}: {s.summary} (teaches {teaches(s)})" for s in steps]
    return "\n".join(
        [
            job.brief.render(),
            "# Route through the lesson",
            *route,
            "\n# Source units (cite only these unit ids; quote exactly)",
            units,
        ]
    )


def as_overview(draft: StepDraft) -> Step:
    return Step(
        id=OVERVIEW_ID,
        kind="overview",
        title=draft.title,
        subgoal_label=draft.subgoal_label,
        introduces=[],
        uses=[],
        segments=draft.segments,
        key_terms=draft.key_terms,
        claims=draft.claims,
        summary=draft.summary,
    )


def write_big_picture(
    caller: Caller, store: Path, job: StepJob, steps: list[Step], budget: int
) -> StepOutcome:
    with closing(open_store(store)) as conn:
        units = cited_units(conn, steps, budget)
        user = render_request(job, steps, units)
        draft = caller.ask(STAGE, user, StepDraft)
        step, notes = drop_failing(conn, as_overview(draft), [])
    error = None if step is not None else "every sentence failed verification"
    return StepOutcome(job.planned, step, units, notes, error, request=user, stage=STAGE)
