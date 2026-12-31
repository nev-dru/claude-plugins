"""Code-mode verifier rules."""

import json

from explain_this.adapters.git import WORKTREE, file_changed_since, read_file, rev_label
from explain_this.models import Lesson, Question
from explain_this.store.queries import node_by_key
from explain_this.verify import Report, VerifyContext, register
from explain_this.verify.runners import run_check

_NEEDS_CHECK = {"trace", "predict", "what_breaks"}


def _unit_stale(ctx: VerifyContext, path: str, rev: str, side: str) -> bool:
    assert ctx.repo is not None
    if side == "old" or not rev:
        return False  # old-side units are content at a fixed commit: they can't change
    if rev.startswith("wt-"):
        return rev_label(WORKTREE, read_file(ctx.repo, path, WORKTREE) or b"") != rev
    return file_changed_since(ctx.repo, path, rev)


@register("code")
def staleness(lesson: Lesson, ctx: VerifyContext, report: Report) -> None:
    if ctx.repo is None:
        return
    seen: set[tuple[str, str]] = set()
    for where, c in lesson.all_citations():
        row = node_by_key(ctx.store, c.unit_id)
        if row is None or not row["path"]:
            continue
        attrs = json.loads(row["attrs"] or "{}")
        rev = str(attrs.get("rev", ""))
        if (row["path"], rev) in seen:
            continue
        seen.add((row["path"], rev))
        if _unit_stale(ctx, row["path"], rev, str(attrs.get("side", "new"))):
            report.stale = True
            report.warn("staleness", where, f"{row['path']} changed since {rev}; lesson is stale")


@register("code")
def run_labels(lesson: Lesson, ctx: VerifyContext, report: Report) -> None:
    del ctx
    for i, step in enumerate(lesson.steps):
        for j, claim in enumerate(step.claims):
            if claim.confidence == "verified_by_run":
                report.error(
                    "run_labels",
                    f"steps[{i}].claims[{j}]",
                    "verified_by_run needs a run behind it; claims carry no check — "
                    "use checked_against_source",
                )


def _cited_path(ctx: VerifyContext, unit_ids: list[str]) -> tuple[str | None, str]:
    """Path and rev a check runs against: the first cited unit of the current code; old-side ("before")
    units only when nothing current is cited."""
    found: list[tuple[str, str, bool]] = []
    for unit_id in unit_ids:
        row = node_by_key(ctx.store, unit_id)
        if row is not None and row["path"]:
            attrs = json.loads(row["attrs"] or "{}")
            found.append((row["path"], str(attrs.get("rev", "")), attrs.get("side") == "old"))
    found.sort(key=lambda f: f[2])  # stable: current units first
    return (found[0][0], found[0][1]) if found else (None, "")


def _pin(ctx: VerifyContext, rev: str) -> str:
    """The commit a check runs against: the cited unit's commit, the working tree, else the indexed commit."""
    if rev.startswith("wt-"):
        return WORKTREE
    if rev:
        return rev
    indexed = ctx.store.execute("SELECT value FROM meta WHERE key = 'indexed_commit'").fetchone()
    return str(indexed[0]) if indexed else "HEAD"


DECOY = "explain-this-decoy-answer"


def answer_pair(q: Question) -> tuple[str, str]:
    """The key as EXPLAIN_ANSWER sees it, and a wrong answer the check must reject."""
    if q.format == "multiple_choice":
        return str(q.answer_key), next(c.id for c in q.choices if c.id != q.answer_key)
    if q.format == "order_steps":
        return ",".join(q.answer_order), ",".join(reversed(q.answer_order))
    return str(q.answer_key), DECOY


def _run_question(q: Question, where: str, ctx: VerifyContext, report: Report) -> None:
    """The check must pass with the key and fail with a wrong answer, or it proves nothing about the key."""
    assert q.check is not None and ctx.repo is not None
    path, rev = _cited_path(ctx, [c.unit_id for c in q.citations])
    key, wrong = answer_pair(q)
    pin = _pin(ctx, rev)
    result = run_check(ctx.repo, pin, q.check, path, ctx.runner_overrides, answer=key)
    if result.status == "pass":
        decoy = run_check(ctx.repo, pin, q.check, path, ctx.runner_overrides, answer=wrong)
        if decoy.status == "fail":
            report.verified_questions.add(q.id)
        else:
            report.error(
                "answer_keys",
                where,
                f"check {decoy.status} with a wrong answer ({wrong!r}); "
                "it must compare the code's behaviour with $EXPLAIN_ANSWER",
            )
    elif result.status == "no_runner":
        report.warn("answer_keys", where, result.output + "; label checked_against_source")
    else:
        report.error("answer_keys", where, f"check {result.status} ({result.runner}): {result.output[-300:]}")


@register("code")
def answer_keys(lesson: Lesson, ctx: VerifyContext, report: Report) -> None:
    numbered = [(f"pre_questions[{i}]", q) for i, q in enumerate(lesson.pre_questions)]
    numbered += [(f"questions[{i}]", q) for i, q in enumerate(lesson.questions)]
    for where, q in numbered:
        if q.check is None:
            if q.type in _NEEDS_CHECK:
                report.warn(
                    "answer_keys", where, f"{q.type} question has no check; label checked_against_source"
                )
        elif ctx.run_checks and ctx.repo is not None:
            _run_question(q, where, ctx, report)
        else:
            report.warn("answer_keys", where, "check skipped (not run); answer key is not verified")
