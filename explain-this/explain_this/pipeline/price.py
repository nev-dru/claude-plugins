"""The model calls one lesson still needs and the most they could cost, worked out before the first one so
the reader can say no. Answers already in the cache are not counted: after a run that stopped, the figure
is what finishing it takes."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace

from explain_this.config import PipelineConfig
from explain_this.cost import Cost, Shown, ask_cost, price_line
from explain_this.llm import ModelError, NotCachedError
from explain_this.models import ConceptMap
from explain_this.pipeline.big_picture import overview_job, write_big_picture
from explain_this.pipeline.concepts import STAGE as CONCEPTS
from explain_this.pipeline.concepts import change_units, concept_requests
from explain_this.pipeline.fix import review_and_fix
from explain_this.pipeline.glossary import write_glossary
from explain_this.pipeline.plan_order import Plan
from explain_this.pipeline.questions import write_questions
from explain_this.pipeline.run import RunJob, find_concepts, plan_steps
from explain_this.pipeline.write_step import StepJob, StepOutcome, step_jobs, write_step
from explain_this.store.db import open_store
from explain_this.tokens import estimate


@dataclass(frozen=True)
class _Ask:
    """One call of a lesson: the tokens it sends besides the code it is shown, those of its usual answer,
    and how often it may be asked, counting the rewrite and the second review of what a review faults."""

    stage: str
    sends: int
    answers: int
    most: int = 2
    shows_code: bool = True  # up to `step_budget_tokens` of it


_STEP = (
    _Ask("write_step", 1500, 1100, most=3),
    _Ask("review", 1500, 600),
    _Ask("novice", 1500, 200, shows_code=False),
)
_OVERVIEW = (_Ask("big_picture", 1000, 700), _Ask("review", 1000, 600))
_QUESTIONS = (_Ask("questions", 2500, 2300),)
_GLOSSARY = (_Ask("glossary", 2500, 1000, most=1), _Ask("review", 1000, 300, most=1))
_ENDING = (*_OVERVIEW, *_QUESTIONS, *_GLOSSARY)
_CONCEPT_ANSWER = 250  # tokens of one concept in the concept map


@dataclass(frozen=True)
class LessonPrice:
    calls: int  # still to make when no answer has to be asked for again
    more: int  # and as many again if answers fail their checks
    cost: Cost  # USD at list prices
    limit_usd: float

    def most(self) -> Shown:
        return Shown(self.calls + self.more, self.cost.highest)

    def line(self) -> str:
        if self.calls == 0:
            return "This lesson needs no model call: every answer is already cached."
        calls = (
            f"This lesson takes up to {self.calls} model call{'' if self.calls == 1 else 's'}, "
            f"and up to {self.more} more if answers fail their checks."
        )
        return price_line(calls, self.cost, self.limit_usd, "it stops, and trying again goes on from there")


@dataclass(frozen=True)
class _Left:
    """What the cache does not hold yet."""

    concepts: list[str]  # requests
    asks: list[_Ask]


def _missing(work: Callable[[], object]) -> bool:
    try:
        work()
    except NotCachedError:
        return True
    except ModelError:  # a stored answer the run would refuse too: it costs nothing more
        return False
    return False


def _cached_step(run: RunJob, job: StepJob) -> StepOutcome | None:
    """A step as the cache holds it, reviewed, or None when some call of it is still to make."""
    try:
        outcome = write_step(run.caller, run.store, job, run.cfg.pipeline.step_budget_tokens)
        return outcome if outcome.step is None else review_and_fix(run.caller, run.store, job, outcome)
    except (NotCachedError, ModelError):
        return None


def _unmapped(run: RunJob, conn: sqlite3.Connection) -> _Left:
    """Before the concept map: its own calls, then a step for each minute, which is the most there can be."""
    units = run.focus.units if run.focus else change_units(conn)
    asked = concept_requests(run.intake.brief(), units, run.cfg.pipeline, run.taught())
    return _Left(asked, [*_STEP * run.intake.minutes, *_ENDING])


def _ending_left(
    run: RunJob, conn: sqlite3.Connection, cmap: ConceptMap, plan: Plan, outcomes: list[StepOutcome]
) -> list[_Ask]:
    """The calls left once every step is written: the big picture, the questions and the glossary."""
    brief, budget = run.intake.brief(), run.cfg.pipeline.step_budget_tokens
    steps = [o.step for o in outcomes if o.step is not None]
    unclear = [t for o in outcomes for t in o.unclear]
    overview = overview_job(plan, cmap, brief, run.lesson_id)

    def big_picture() -> None:
        outcome = write_big_picture(run.caller, run.store, overview, steps, budget)
        if outcome.step is not None:
            review_and_fix(run.caller, run.store, overview, outcome, novice=False)

    def questions() -> object:
        return write_questions(run.caller, conn, brief, steps, cmap, budget)

    def glossary() -> object:
        return write_glossary(run.caller, conn, brief, steps, cmap, unclear, budget, run.taught_in())

    parts = ((big_picture, _OVERVIEW), (questions, _QUESTIONS), (glossary, _GLOSSARY))
    return [ask for work, asks in parts if _missing(work) for ask in asks]


def _left(run: RunJob) -> _Left:
    """`run` holds a caller that only reads the cache."""
    with closing(open_store(run.store)) as conn:
        try:
            found, _ = find_concepts(run, conn)
        except NotCachedError:
            return _unmapped(run, conn)
        cmap, plan = plan_steps(run, conn, found)
        jobs = step_jobs(plan, cmap, run.intake.brief(), run.lesson_id)
        written = [o for job in jobs if (o := _cached_step(run, job)) is not None]
        if len(written) < len(jobs):
            return _Left([], [*_STEP * (len(jobs) - len(written)), *_ENDING])
        return _Left([], _ending_left(run, conn, cmap, plan, written))


def _cost(ask: _Ask, pipeline: PipelineConfig) -> Cost:
    shown = pipeline.step_budget_tokens if ask.shows_code else 0
    return ask_cost(pipeline, ask.stage, ask.sends + shown, ask.answers, ask.most)


def price_lesson(run: RunJob) -> LessonPrice:
    """Makes no model call: `run`'s caller is only asked what it has cached."""
    pipeline = run.cfg.pipeline
    left = _left(replace(run, caller=run.caller.peeking()))
    answer = _CONCEPT_ANSWER * run.intake.minutes
    cost = Cost(0.0, 0.0)
    for request in left.concepts:
        cost += ask_cost(pipeline, CONCEPTS, estimate(request), answer)
    for ask in left.asks:
        cost += _cost(ask, pipeline)
    calls = len(left.concepts) + len(left.asks)
    more = len(left.concepts) + sum(a.most - 1 for a in left.asks)
    return LessonPrice(calls, more, cost, pipeline.max_cost_usd)
