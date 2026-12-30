import json
import sqlite3
from pathlib import Path

from explain_this.config import PipelineConfig
from explain_this.llm import Caller
from explain_this.models import ConceptMap
from explain_this.pipeline.intake import Brief
from explain_this.pipeline.novice import as_problem, novice_flags, render_novice
from explain_this.pipeline.plan_order import plan_lesson
from explain_this.pipeline.write_step import StepJob, step_jobs
from tests.model_fakes import ScriptedAsker
from tests.pipeline_fakes import concepts_json, py_shop, steps_for


def jobs(conn: sqlite3.Connection) -> list[StepJob]:
    cmap = ConceptMap.model_validate_json(concepts_json(conn))
    lesson_id = int(
        conn.execute("INSERT INTO lessons(slug, kind) VALUES ('t', 'code') RETURNING id").fetchone()[0]
    )
    return step_jobs(plan_lesson(conn, cmap), cmap, Brief("understand", "new", 6), lesson_id)


def test_the_novice_sees_taught_concepts_but_no_code(tmp_path: Path) -> None:
    _, _, conn = py_shop(tmp_path)
    text = render_novice(jobs(conn)[1], steps_for(conn)[1])
    assert (
        "- Discount rule (also called: apply_discount): A discount is a percentage" in text
        and "- Discounted checkout (also called: discount_percent, discounted_total):" in text
    )
    assert "sentence 1: Now that you know the discount rule" in text
    assert "def checkout(" not in text and "###" not in text


def test_flags_outside_the_step_are_ignored(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    reply = {
        "flags": [
            {"item": "sentence 9", "term": "x", "note": "no such sentence"},
            {"item": "sentence 1", "term": "cap", "note": "which cap?"},
        ]
    }
    caller = Caller(ScriptedAsker({"novice": [json.dumps(reply)]}), sp, PipelineConfig())
    flags = novice_flags(caller, jobs(conn)[0], steps_for(conn)[0])
    assert [as_problem(f) for f in flags] == ["sentence 1: uses `cap` before it is explained: which cap?"]


def test_the_novice_sees_each_concepts_terms(tmp_path: Path) -> None:
    _, _, conn = py_shop(tmp_path)
    assert "(also called: apply_discount)" in render_novice(jobs(conn)[0], steps_for(conn)[0])


def test_flags_for_words_the_sentence_lacks_are_ignored(tmp_path: Path) -> None:
    """Final review 1: a flag must name a word its sentence uses, in a sentence the step has."""
    _, sp, conn = py_shop(tmp_path)
    reply = {
        "flags": [
            {"item": "sentence 0", "term": "cap", "note": "no sentence 0"},
            {"item": "sentence 1", "term": "zebra", "note": "not in the sentence"},
            {"item": "sentence 1", "term": "Cap", "note": "which cap?"},
        ]
    }
    caller = Caller(ScriptedAsker({"novice": [json.dumps(reply)]}), sp, PipelineConfig())
    assert [f.term for f in novice_flags(caller, jobs(conn)[0], steps_for(conn)[0])] == ["Cap"]
