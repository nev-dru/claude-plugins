import json
import sqlite3
from collections.abc import Callable
from pathlib import Path

from explain_this.config import PipelineConfig
from explain_this.llm import Ask, Caller
from explain_this.models import ConceptMap
from explain_this.pipeline.fix import review_and_fix
from explain_this.pipeline.intake import Brief
from explain_this.pipeline.plan_order import plan_lesson
from explain_this.pipeline.write_step import StepJob, StepOutcome, step_jobs, write_step
from tests.model_fakes import ScriptedAsker
from tests.pipeline_fakes import APPLY, NO_FLAGS, RAISE, cite, concepts_json, py_shop, step1_draft

Draft = Callable[[sqlite3.Connection], dict[str, object]]


def first_job(conn: sqlite3.Connection) -> StepJob:
    cmap = ConceptMap.model_validate_json(concepts_json(conn))
    lesson_id = int(
        conn.execute("INSERT INTO lessons(slug, kind) VALUES ('t', 'code') RETURNING id").fetchone()[0]
    )
    return step_jobs(plan_lesson(conn, cmap), cmap, Brief("understand", "somewhat", 6), lesson_id)[0]


def verdicts(*items: tuple[str, str]) -> str:
    return json.dumps({"items": [{"item": i, "verdict": v, "note": f"{v} per the code"} for i, v in items]})


ALL_GOOD = verdicts(
    ("sentence 1", "supported"),
    ("sentence 2", "supported"),
    ("sentence 3", "supported"),
    ("claim 1", "supported"),
)
FIXED = "A percent outside that range raises ValueError instead of being clamped."


def fixed_draft(conn: sqlite3.Connection) -> dict[str, object]:
    d = step1_draft(conn)
    d["segments"][1] = {"text": FIXED, "target": [cite(conn, APPLY, RAISE)]}  # type: ignore[index]
    return d


def bad_quotes(*sentences: int) -> Draft:
    """The rewrite, with a quote that is not in the code under each of these sentences."""

    def draft(conn: sqlite3.Connection) -> dict[str, object]:
        d = fixed_draft(conn)
        for j in sentences:
            d["segments"][j - 1]["target"] = [cite(conn, APPLY, "this text is not in the unit")]  # type: ignore[index]
        return d

    return draft


def run_fix(
    tmp_path: Path,
    drafts: list[Draft],
    reviews: list[str],
    novice: list[str | Callable[[Ask], str]] | None = None,
) -> tuple[ScriptedAsker, StepOutcome]:
    _, sp, conn = py_shop(tmp_path)
    job = first_job(conn)
    asker = ScriptedAsker(
        {
            "write_step": [json.dumps(d(conn)) for d in drafts],
            "review": list(reviews),
            "novice": list(novice) if novice is not None else [lambda _: NO_FLAGS],
        }
    )
    caller = Caller(asker, sp, PipelineConfig())
    return asker, review_and_fix(caller, sp, job, write_step(caller, sp, job, 6000))


def writes(asker: ScriptedAsker) -> list[str]:
    return [a.user for a in asker.asks if a.stage == "write_step"]


def test_a_rejected_sentence_is_rewritten_from_the_reviewers_notes(tmp_path: Path) -> None:
    first = verdicts(
        ("sentence 1", "supported"),
        ("sentence 2", "wrong"),
        ("sentence 3", "supported"),
        ("claim 1", "supported"),
    )
    asker, out = run_fix(tmp_path, [step1_draft, fixed_draft], [first, ALL_GOOD])
    assert len(writes(asker)) == 2
    again = writes(asker)[1]
    assert "## Your previous answer" in again and "- reviewer: sentence 2: wrong: wrong per the code" in again
    assert out.step is not None and out.error is None and out.step.segments[1].text == FIXED
    assert "s1: rewrote the step from the review notes" in out.notes


def test_an_unsupported_claim_is_relabelled_without_a_rewrite(tmp_path: Path) -> None:
    review = verdicts(
        ("sentence 1", "supported"),
        ("sentence 2", "supported"),
        ("sentence 3", "supported"),
        ("claim 1", "unsupported"),
    )
    asker, out = run_fix(tmp_path, [step1_draft], [review])
    assert len(writes(asker)) == 1
    assert out.step is not None and out.step.claims[0].confidence == "inferred"
    assert "s1: relabelled claim 1 inferred: unsupported per the code" in out.notes


def test_a_rewrite_is_verified_like_a_first_draft(tmp_path: Path) -> None:
    """Review focus 1: a rewrite with a bad quote loses that sentence before the second review sees it."""
    first = verdicts(
        ("sentence 1", "supported"),
        ("sentence 2", "wrong"),
        ("sentence 3", "supported"),
        ("claim 1", "supported"),
    )
    second = verdicts(("sentence 1", "supported"), ("sentence 2", "supported"), ("claim 1", "supported"))
    asker, out = run_fix(tmp_path, [step1_draft, bad_quotes(3)], [first, second])
    reviewed = [a.user for a in asker.asks if a.stage == "review"][1]
    assert "sentence 3:" not in reviewed
    assert any(n.startswith("s1: dropped sentence 3: quote not found verbatim") for n in out.notes)
    assert out.step is not None and len(out.step.segments) == 2


def test_a_step_still_wrong_after_the_rewrite_is_rejected(tmp_path: Path) -> None:
    wrong = verdicts(
        ("sentence 1", "wrong"), ("sentence 2", "wrong"), ("sentence 3", "wrong"), ("claim 1", "wrong")
    )
    asker, out = run_fix(tmp_path, [step1_draft, step1_draft], [wrong, wrong])
    assert len(writes(asker)) == 2 and out.step is None
    assert out.error is not None and out.error.startswith(
        "the reviewer rejected every sentence: sentence 1: wrong: wrong per the code"
    )


def test_novice_flags_feed_the_rewrite_and_leftovers_are_notes(tmp_path: Path) -> None:
    flag = '{"flags": [{"item": "sentence 2", "term": "clamped", "note": "never explained"}]}'
    left = '{"flags": [{"item": "sentence 1", "term": "cap", "note": "which cap?"}]}'
    asker, out = run_fix(tmp_path, [step1_draft, fixed_draft], [ALL_GOOD, ALL_GOOD], [flag, left])
    assert (
        "- novice reader: sentence 2: uses `clamped` before it is explained: never explained"
        in writes(asker)[1]
    )
    assert out.step is not None and out.novice_flags == 1 and out.unclear == ["clamped", "cap"]
    assert "s1: novice: sentence 1: uses `cap` before it is explained: which cap?" in out.notes


def test_a_novice_flag_never_costs_a_supported_step(tmp_path: Path) -> None:
    """Final review 1: novice flags are warnings. A rewrite they caused that the reviewer rejects is thrown
    away, and the first, fully supported version is kept."""
    flag = '{"flags": [{"item": "sentence 2", "term": "clamped", "note": "never explained"}]}'
    wrong = verdicts(
        ("sentence 1", "wrong"), ("sentence 2", "wrong"), ("sentence 3", "wrong"), ("claim 1", "wrong")
    )
    _, out = run_fix(tmp_path, [step1_draft, fixed_draft], [ALL_GOOD, wrong], [flag, NO_FLAGS])
    assert out.step is not None and out.error is None and len(out.step.segments) == 3
    assert out.step.segments[1].text != FIXED
    assert "s1: kept the first version: the rewrite had more problems" in out.notes


def test_a_rewrite_thrown_away_leaves_no_note_of_what_it_did(tmp_path: Path) -> None:
    """A reported flaw: 'a "rewrote the step" note can show when the rewrite was thrown away'."""
    flag = '{"flags": [{"item": "sentence 2", "term": "clamped", "note": "never explained"}]}'
    wrong = verdicts(("sentence 1", "wrong"), ("sentence 2", "wrong"), ("claim 1", "wrong"))
    _, out = run_fix(tmp_path, [step1_draft, bad_quotes(3)], [ALL_GOOD, wrong], [flag, NO_FLAGS])
    assert out.step is not None and len(out.step.segments) == 3
    assert out.notes == [
        "s1: kept the first version: the rewrite had more problems",
        "s1: novice: sentence 2: uses `clamped` before it is explained: never explained",
    ]


def test_a_rewrite_with_no_sentence_left_is_said_to_be_thrown_away(tmp_path: Path) -> None:
    flag = '{"flags": [{"item": "sentence 2", "term": "clamped", "note": "never explained"}]}'
    _, out = run_fix(tmp_path, [step1_draft, bad_quotes(1, 2, 3)], [ALL_GOOD], [flag])
    assert out.step is not None and len(out.step.segments) == 3
    assert out.notes == [
        "s1: kept the first version: the rewrite had no sentence that passed its checks",
        "s1: novice: sentence 2: uses `clamped` before it is explained: never explained",
    ]


def test_a_failing_novice_pass_means_no_flags(tmp_path: Path) -> None:
    """Final review 2: the novice pass is advisory; a model error there never fails the step."""
    _, out = run_fix(tmp_path, [step1_draft], [ALL_GOOD], [lambda _: "not json"])
    assert out.step is not None and out.error is None
    assert any(n.startswith("s1: novice pass skipped:") for n in out.notes)
