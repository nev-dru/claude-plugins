"""Stage 7 with fixing. A step the
review finds problems in is rewritten once from the notes, checked like a first draft, and reviewed
again; review.apply_verdicts then drops what is still wrong and relabels unsupported claims."""

from contextlib import closing
from pathlib import Path

from explain_this.llm import Caller, ModelError, repair_request
from explain_this.models import Step
from explain_this.pipeline.big_picture import STAGE as BIG_PICTURE
from explain_this.pipeline.big_picture import as_overview
from explain_this.pipeline.novice import NoviceFlag, as_problem, novice_flags
from explain_this.pipeline.review import Verdicts, apply_verdicts, judge, to_fix
from explain_this.pipeline.write_step import StepDraft, StepJob, StepOutcome, as_draft, drop_failing, to_step
from explain_this.store.db import open_store


def rewrite(
    caller: Caller, store: Path, job: StepJob, outcome: StepOutcome, problems: list[str]
) -> tuple[Step | None, list[str]]:
    """One rewrite, then the first draft's checks (citations, words to avoid); only what passes is
    reviewed. The notes describe the rewrite, so they belong in the report only when it is kept."""
    assert outcome.step is not None
    request = repair_request(outcome.request, as_draft(outcome.step).model_dump_json(), problems, "step")
    draft = caller.ask(outcome.stage, request, StepDraft)
    built = as_overview(draft) if outcome.stage == BIG_PICTURE else to_step(draft, job.planned)
    with closing(open_store(store)) as conn:
        step, notes = drop_failing(conn, built, job.later_terms)
    return step, [f"{job.planned.id}: rewrote the step from the review notes", *notes]


def _check(
    caller: Caller, job: StepJob, step: Step, context: str, novice: bool
) -> tuple[Verdicts, list[NoviceFlag], list[str]]:
    """The reviewer's verdicts and the novice's flags for one version of the step. The novice pass is
    advisory: if the model can't answer it, there are no flags and a note says so."""
    verdicts = judge(caller, step, context)
    if not novice:
        return verdicts, [], []
    try:
        return verdicts, novice_flags(caller, job, step), []
    except ModelError as exc:
        return verdicts, [], [f"{job.planned.id}: novice pass skipped: {exc}"]


def _problems(step: Step, verdicts: Verdicts, flags: list[NoviceFlag]) -> list[str]:
    return [f"reviewer: {p}" for p in to_fix(step, verdicts)] + [
        f"novice reader: {as_problem(f)}" for f in flags
    ]


def _finish(
    outcome: StepOutcome, job: StepJob, step: Step, verdicts: Verdicts, flags: list[NoviceFlag]
) -> None:
    reviewed, notes = apply_verdicts(step, verdicts)
    outcome.notes.extend(notes)
    outcome.notes.extend(
        f"{job.planned.id}: novice: {as_problem(f)}" for f in flags
    )  # a warning, never a drop
    outcome.novice_flags = len(flags)
    outcome.step = reviewed
    if reviewed is None:  # its reasons, or the learner can't tell a bad step from a strict reviewer
        why = "; ".join(n.split(": dropped ", 1)[-1] for n in notes)
        outcome.error = f"the reviewer rejected every sentence: {why}"


Version = tuple[Step, Verdicts, list[NoviceFlag]]


def _worse(new: Version, old: Version) -> bool:
    """A rewrite is worse if the reviewer rejects all of it while the first version keeps something, or if
    it has more problems. Novice flags are warnings: they never cost a step the reviewer accepted."""
    if apply_verdicts(new[0], new[1])[0] is None and apply_verdicts(old[0], old[1])[0] is not None:
        return True
    return len(_problems(*new)) > len(_problems(*old))


def review_and_fix(
    caller: Caller, store: Path, job: StepJob, outcome: StepOutcome, *, novice: bool = True
) -> StepOutcome:
    """`novice=False` for the big-picture step: it names later concepts on purpose."""
    assert outcome.step is not None
    verdicts, flags, notes = _check(caller, job, outcome.step, outcome.context, novice)
    outcome.notes.extend(notes)
    best: Version = (outcome.step, verdicts, flags)
    seen = [f.term for f in flags]
    if problems := _problems(*best):
        rewritten, about_rewrite = rewrite(caller, store, job, outcome, problems)
        kept_first = f"{job.planned.id}: kept the first version: the rewrite had"
        if rewritten is None:
            outcome.notes.append(f"{kept_first} no sentence that passed its checks")
        else:
            verdicts, flags, notes = _check(caller, job, rewritten, outcome.context, novice)
            outcome.notes.extend(notes)
            seen += [f.term for f in flags]
            if _worse((rewritten, verdicts, flags), best):
                outcome.notes.append(f"{kept_first} more problems")
            else:
                outcome.notes.extend(about_rewrite)
                best = (rewritten, verdicts, flags)
    outcome.unclear = list(dict.fromkeys(seen))
    _finish(outcome, job, *best)
    return outcome
