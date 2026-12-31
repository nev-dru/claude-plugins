"""Stage 7, novice pass: reads a step knowing only the concepts taught so far, and flags
anything used before it is explained. Flags go to the one rewrite (fix.py); leftovers are notes."""

from pydantic import BaseModel, ConfigDict, Field

from explain_this.llm import Caller
from explain_this.models import Concept, Step
from explain_this.pipeline.write_step import StepJob

STAGE = "novice"


class NoviceFlag(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: str = Field(pattern=r"^sentence \d+$")
    term: str = Field(min_length=1)
    note: str


class NoviceOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    flags: list[NoviceFlag]


def taught_so_far(job: StepJob) -> list[Concept]:
    by_id = job.concepts.by_id()
    ids = [c for p in job.earlier for c in p.introduces] + job.planned.uses + job.planned.introduces
    return [by_id[i] for i in dict.fromkeys(ids) if i in by_id]


def _also(c: Concept) -> str:
    """The concept's other names, so its own identifier isn't flagged as unexplained."""
    others = [t for t in c.surface_terms if t.lower() != c.name.lower()]
    return f" (also called: {', '.join(others)})" if others else ""


def render_novice(job: StepJob, step: Step) -> str:
    lines = [job.brief.render(), "# What the learner has been taught so far (and this step introduces)"]
    lines += [f"- {c.name}{_also(c)}: {c.definition}" for c in taught_so_far(job)]
    lines.append(f"\n# Step to read as the learner: {step.title}")
    lines += [f"sentence {j}: {s.text}" for j, s in enumerate(step.segments, 1)]
    return "\n".join(lines)


def novice_flags(caller: Caller, job: StepJob, step: Step) -> list[NoviceFlag]:
    """Terms the learner meets before anything explains them. A flag about a sentence the step lacks, or a
    word its sentence doesn't use, is dropped."""
    out = caller.ask(STAGE, render_novice(job, step), NoviceOut)
    return [f for f in out.flags if _in_sentence(f, step)]


def _in_sentence(f: NoviceFlag, step: Step) -> bool:
    n = int(f.item.split()[1])
    return 1 <= n <= len(step.segments) and f.term.lower() in step.segments[n - 1].text.lower()


def as_problem(f: NoviceFlag) -> str:
    return f"{f.item}: uses `{f.term}` before it is explained: {f.note}"
