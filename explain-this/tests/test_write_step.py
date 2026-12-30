import copy
import json
import sqlite3
from pathlib import Path

from explain_this.config import PipelineConfig
from explain_this.llm import Caller
from explain_this.models import ConceptMap
from explain_this.pipeline.intake import Brief
from explain_this.pipeline.plan_order import plan_lesson
from explain_this.pipeline.write_step import StepJob, step_jobs, write_step
from tests.model_fakes import ScriptedAsker
from tests.pipeline_fakes import APPLY, concepts_json, key, py_shop, step1_draft


def first_job(conn: sqlite3.Connection) -> StepJob:
    cmap = ConceptMap.model_validate_json(concepts_json(conn))
    lesson_id = int(
        conn.execute("INSERT INTO lessons(slug, kind) VALUES ('t', 'code') RETURNING id").fetchone()[0]
    )
    return step_jobs(plan_lesson(conn, cmap), cmap, Brief("understand", "somewhat", 6), lesson_id)[0]


def run_first(tmp_path: Path, *drafts: dict[str, object]) -> tuple[ScriptedAsker, object, sqlite3.Connection]:
    _, sp, conn = py_shop(tmp_path)
    job = first_job(conn)
    asker = ScriptedAsker({"write_step": [json.dumps(d) for d in drafts]})
    return asker, write_step(Caller(asker, sp, PipelineConfig()), sp, job, 6000), conn


def test_good_draft_becomes_the_planned_step(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    asker = ScriptedAsker({"write_step": [json.dumps(step1_draft(conn))]})
    job = first_job(conn)
    out = write_step(Caller(asker, sp, PipelineConfig()), sp, job, 6000)
    assert out.step is not None and out.error is None and out.notes == []
    assert (out.step.id, out.step.introduces, out.step.uses) == ("s1", ["discount_rule"], [])
    user = asker.asks[0].user
    assert "Step s1: Discount rule" in user and key(conn, APPLY) in user
    assert "discounted_total" in user.split("# Words to avoid")[1].split("#")[0]
    status = conn.execute("SELECT status FROM lesson_steps WHERE step_key = 's1'").fetchone()[0]
    reasons = {r[0] for r in conn.execute("SELECT reason FROM step_context")}
    assert status == "written" and "target" in reasons


def test_bad_quote_is_retried_with_the_problem(tmp_path: Path) -> None:
    _, _, conn0 = py_shop(tmp_path / "probe")
    bad = copy.deepcopy(step1_draft(conn0))
    bad["segments"][1]["target"][0]["quote"] = "raise KeyError(oops)"  # type: ignore[index]
    asker, out, _ = run_first(tmp_path, bad, step1_draft(conn0))
    assert out.step is not None and len(out.step.segments) == 3  # type: ignore[attr-defined]
    assert asker.count("write_step") == 2
    assert "Problems to fix" in asker.asks[1].user and "not found verbatim" in asker.asks[1].user


def test_still_failing_sentence_is_dropped(tmp_path: Path) -> None:
    _, _, conn0 = py_shop(tmp_path / "probe")
    bad = copy.deepcopy(step1_draft(conn0))
    bad["segments"][1]["target"][0]["quote"] = "raise KeyError(oops)"  # type: ignore[index]
    _, out, _ = run_first(tmp_path, bad, bad)
    assert out.step is not None and len(out.step.segments) == 2  # type: ignore[attr-defined]
    assert any("dropped sentence 2" in n for n in out.notes)  # type: ignore[attr-defined]


def test_a_later_steps_word_is_not_allowed(tmp_path: Path) -> None:
    _, _, conn0 = py_shop(tmp_path / "probe")
    early = copy.deepcopy(step1_draft(conn0))
    early["segments"][0]["text"] = "This is what discounted_total relies on."  # type: ignore[index]
    asker, out, _ = run_first(tmp_path, early, early)
    assert "discounted_total" in asker.asks[1].user.split("## Problems to fix")[1]
    assert len(out.step.segments) == 2  # type: ignore[attr-defined]


def test_verified_by_run_claim_is_dropped(tmp_path: Path) -> None:
    _, _, conn0 = py_shop(tmp_path / "probe")
    d = copy.deepcopy(step1_draft(conn0))
    d["claims"][0]["confidence"] = "verified_by_run"  # type: ignore[index]
    _, out, _ = run_first(tmp_path, d, d)
    assert out.step.claims == []  # type: ignore[attr-defined]


def test_every_sentence_failing_fails_the_step(tmp_path: Path) -> None:
    _, _, conn0 = py_shop(tmp_path / "probe")
    d = copy.deepcopy(step1_draft(conn0))
    for s in d["segments"]:  # type: ignore[attr-defined]
        s["target"][0]["quote"] = "not in the code at all"
    _, out, conn = run_first(tmp_path, d, d)
    assert out.step is None and "every sentence" in str(out.error)  # type: ignore[attr-defined]
    assert conn.execute("SELECT status FROM lesson_steps").fetchone()[0] == "failed"


def test_words_to_avoid_leave_out_terms_already_introduced(tmp_path: Path) -> None:
    _, _, conn = py_shop(tmp_path)
    cmap = ConceptMap.model_validate_json(concepts_json(conn))
    cmap.concepts[1].surface_terms.append("apply_discount")
    lesson_id = int(
        conn.execute("INSERT INTO lessons(slug, kind) VALUES ('t', 'code') RETURNING id").fetchone()[0]
    )
    jobs = step_jobs(plan_lesson(conn, cmap), cmap, Brief("understand", "somewhat", 6), lesson_id)
    assert "apply_discount" not in jobs[0].later_terms and "discounted_total" in jobs[0].later_terms
