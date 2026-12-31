import json
from pathlib import Path

from explain_this.config import PipelineConfig
from explain_this.llm import Caller
from explain_this.models import ConceptMap
from explain_this.pipeline.intake import Brief
from explain_this.pipeline.questions import write_questions
from tests.model_fakes import ScriptedAsker
from tests.pipeline_fakes import RAISE, concepts_json, py_shop, questions_json, steps_for

BRIEF = Brief("understand", "somewhat", 6)


def test_questions_title_and_summary(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    asker = ScriptedAsker({"questions": [questions_json(conn)]})
    cmap = ConceptMap.model_validate_json(concepts_json(conn))
    out, notes = write_questions(
        Caller(asker, sp, PipelineConfig()), conn, BRIEF, steps_for(conn), cmap, 6000
    )
    assert out.title == "Discounts at checkout" and [q.id for q in out.questions] == ["q1", "q2", "q3"]
    assert notes == [] and asker.count("questions") == 1
    user = asker.asks[0].user
    assert "## s1 The discount rule (introduces discount_rule)" in user
    assert "- discounted_checkout: Discounted checkout" in user and RAISE in user


def test_question_with_a_bad_citation_is_retried_then_dropped(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    bad = json.loads(questions_json(conn))
    bad["questions"][2]["citations"][0]["quote"] = "nothing like this anywhere"
    asker = ScriptedAsker({"questions": [json.dumps(bad), json.dumps(bad)]})
    cmap = ConceptMap.model_validate_json(concepts_json(conn))
    out, notes = write_questions(
        Caller(asker, sp, PipelineConfig()), conn, BRIEF, steps_for(conn), cmap, 6000
    )
    assert [q.id for q in out.questions] == ["q1", "q2"] and any(n.startswith("dropped q3") for n in notes)
    assert asker.count("questions") == 2 and "Problems to fix" in asker.asks[1].user


def test_model_answer_with_a_repeated_question_id_is_invalid(tmp_path: Path) -> None:
    """Code review 6: a repeated id goes back to the model as a validation error."""
    import pytest
    from pydantic import ValidationError

    from explain_this.pipeline.questions import QuestionsOut

    _, _, conn = py_shop(tmp_path)
    reply = json.loads(questions_json(conn))
    reply["questions"][1]["id"] = reply["pre_questions"][0]["id"]
    with pytest.raises(ValidationError, match="repeated question id"):
        QuestionsOut.model_validate(reply)
