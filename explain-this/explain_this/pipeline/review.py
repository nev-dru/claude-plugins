"""Stage 7, review: each sentence and claim is judged against the units the writer saw. What
needs fixing goes back to the writer once (fix.py). After that, a sentence that isn't `supported` is
dropped, a `wrong` or unjudged claim is dropped, and an `unsupported` claim is relabelled `inferred`."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from explain_this.llm import Caller
from explain_this.models import Citation, Claim, Segment, Step

STAGE = "review"


class ReviewItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: str = Field(pattern=r"^(sentence|claim) \d+$")
    verdict: Literal["supported", "unsupported", "wrong"]
    note: str


class ReviewOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[ReviewItem]


Verdicts = dict[str, ReviewItem]


def _cites(cs: list[Citation]) -> list[str]:
    return [f"    cites {c.unit_id}: {c.quote}" for c in cs]


def render_review(step: Step, context: str) -> str:
    lines = [f"# Step to check: {step.title}"]
    for j, s in enumerate(step.segments, 1):
        lines += [f"sentence {j}: {s.text}", *_cites(s.target)]
    for j, cl in enumerate(step.claims, 1):
        lines += [f"claim {j}: {cl.text}", *_cites(cl.citations)]
    return "\n".join([*lines, "\n# Source units", context])


def judge(caller: Caller, step: Step, context: str) -> Verdicts:
    return {i.item: i for i in caller.ask(STAGE, render_review(step, context), ReviewOut).items}


def _problem(label: str, v: ReviewItem | None, *, claim: bool) -> str | None:
    """Why this item needs a rewrite, or None. Fails closed: an item never judged is a problem. An
    unsupported claim is not: it is relabelled `inferred`."""
    if v is None:
        return f"{label}: not reviewed"
    if v.verdict == "supported" or (claim and v.verdict == "unsupported"):
        return None
    return f"{label}: {v.verdict}: {v.note}"


def to_fix(step: Step, verdicts: Verdicts) -> list[str]:
    labels = [(f"sentence {j}", False) for j in range(1, len(step.segments) + 1)]
    labels += [(f"claim {j}", True) for j in range(1, len(step.claims) + 1)]
    return [p for label, claim in labels if (p := _problem(label, verdicts.get(label), claim=claim))]


def _segments(step: Step, verdicts: Verdicts, notes: list[str]) -> list[Segment]:
    kept: list[Segment] = []
    for j, s in enumerate(step.segments, 1):
        if (p := _problem(f"sentence {j}", verdicts.get(f"sentence {j}"), claim=False)) is None:
            kept.append(s)
        else:
            notes.append(f"{step.id}: dropped {p}")
    return kept


def _claims(step: Step, verdicts: Verdicts, notes: list[str]) -> list[Claim]:
    kept: list[Claim] = []
    for j, c in enumerate(step.claims, 1):
        v = verdicts.get(f"claim {j}")
        if (p := _problem(f"claim {j}", v, claim=True)) is not None:
            notes.append(f"{step.id}: dropped {p}")
        elif v is not None and v.verdict == "unsupported":
            notes.append(f"{step.id}: relabelled claim {j} inferred: {v.note}")
            kept.append(c.model_copy(update={"confidence": "inferred"}))
        else:
            kept.append(c)
    return kept


def apply_verdicts(step: Step, verdicts: Verdicts) -> tuple[Step | None, list[str]]:
    notes: list[str] = []
    segments = _segments(step, verdicts, notes)
    claims = _claims(step, verdicts, notes)
    if not segments:
        return None, notes
    return step.model_copy(update={"segments": segments, "claims": claims}), notes
