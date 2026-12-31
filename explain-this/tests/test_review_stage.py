import json
from pathlib import Path

from explain_this.config import PipelineConfig
from explain_this.llm import Caller
from explain_this.models import Step
from explain_this.pipeline.review import apply_verdicts, judge
from tests.model_fakes import ScriptedAsker
from tests.pipeline_fakes import APPLY, key, py_shop, steps_for


def review_step(caller: Caller, step: Step, context: str) -> tuple[Step | None, list[str]]:
    return apply_verdicts(step, judge(caller, step, context))


def test_wrong_and_unsupported_items_are_dropped(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    step = steps_for(conn)[0]
    reply = {
        "items": [
            {"item": "sentence 1", "verdict": "supported", "note": "shown"},
            {"item": "sentence 2", "verdict": "wrong", "note": "it raises; it does not clamp"},
            {"item": "claim 1", "verdict": "unsupported", "note": "not shown"},
        ]
    }
    asker = ScriptedAsker({"review": [json.dumps(reply)]})
    kept, notes = review_step(Caller(asker, sp, PipelineConfig()), step, "### ctx\ncode here")
    assert kept is not None
    assert [s.text for s in kept.segments] == [step.segments[0].text]
    assert [c.confidence for c in kept.claims] == ["inferred"]
    assert "s1: dropped sentence 2: wrong: it raises; it does not clamp" in notes
    assert (
        "s1: relabelled claim 1 inferred: not shown" in notes
        and "s1: dropped sentence 3: not reviewed" in notes
    )
    user = asker.asks[0].user
    assert (
        "sentence 1: The new pricing code" in user
        and f"cites {key(conn, APPLY)}:" in user
        and "### ctx" in user
    )


def test_rejecting_every_sentence_rejects_the_step(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    step = steps_for(conn)[1]
    reply = {"items": [{"item": f"sentence {i}", "verdict": "wrong", "note": "no"} for i in (1, 2)]}
    kept, _ = review_step(
        Caller(ScriptedAsker({"review": [json.dumps(reply)]}), sp, PipelineConfig()), step, ""
    )
    assert kept is None


def test_an_empty_review_approves_nothing(tmp_path: Path) -> None:
    """Fails closed: text the reviewer never judged never reaches the learner."""
    _, sp, conn = py_shop(tmp_path)
    step = steps_for(conn)[0]
    kept, notes = review_step(
        Caller(ScriptedAsker({"review": [json.dumps({"items": []})]}), sp, PipelineConfig()), step, ""
    )
    assert kept is None and "s1: dropped sentence 1: not reviewed" in notes
