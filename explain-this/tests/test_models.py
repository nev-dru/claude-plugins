import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from explain_this.cli import main
from explain_this.models import Citation, ConceptMap, Lesson, Question
from explain_this.tokens import estimate

CIT = {"unit_id": "a.py@abc:L1-2", "quote": "x = 1"}


def question(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "q1",
        "type": "purpose",
        "format": "flashcard",
        "prompt": "Why?",
        "concepts": ["c1"],
        "explanation": "Because.",
        "citations": [CIT],
        "answer_key": "Because it validates input.",
        "checklist": ["mentions validation", "mentions range"],
    }
    base.update(overrides)
    return base


def test_multiple_choice_needs_three_choices_and_valid_key() -> None:
    with pytest.raises(ValidationError, match="at least 3 choices"):
        Question.model_validate(question(format="multiple_choice", choices=[{"id": "a", "text": "A"}]))
    with pytest.raises(ValidationError, match="answer_key must be a choice id"):
        Question.model_validate(
            question(
                format="multiple_choice",
                answer_key="z",
                choices=[{"id": i, "text": i, "why_wrong": "no"} for i in "abc"],
            )
        )


def test_multiple_choice_wrong_choices_need_why_wrong() -> None:
    with pytest.raises(ValidationError, match="why_wrong"):
        Question.model_validate(
            question(
                format="multiple_choice",
                answer_key="a",
                choices=[{"id": "a", "text": "A"}, {"id": "b", "text": "B"}, {"id": "c", "text": "C"}],
            )
        )


def test_flashcard_needs_two_to_four_checklist_items() -> None:
    with pytest.raises(ValidationError, match="checklist"):
        Question.model_validate(question(checklist=["only one"]))


def test_order_steps_needs_answer_order_matching_items() -> None:
    items = [{"id": i, "text": i, "citation": CIT} for i in "abc"]
    common: dict[str, object] = {"format": "order_steps", "items": items, "answer_key": None, "checklist": []}
    ok = Question.model_validate(question(**common, answer_order=["c", "a", "b"]))
    assert ok.answer_order == ["c", "a", "b"]
    with pytest.raises(ValidationError, match="answer_order"):
        Question.model_validate(question(**common, answer_order=["a", "b"]))


def test_click_lines_needs_answer_lines() -> None:
    with pytest.raises(ValidationError, match="answer_lines"):
        Question.model_validate(question(format="click_lines", answer_key=None, checklist=[]))


def test_check_only_on_formats_with_a_comparable_answer() -> None:
    """A check compares EXPLAIN_ANSWER with the code's behaviour; flashcards and line clicks have none."""
    with pytest.raises(ValidationError, match="check"):
        Question.model_validate(question(check={"language": "python", "code": "pass\n"}))


def test_citation_quote_must_not_be_blank() -> None:
    with pytest.raises(ValidationError):
        Citation.model_validate({"unit_id": "x", "quote": "  "})


def test_concept_map_by_id() -> None:
    cm = ConceptMap.model_validate(
        {
            "concepts": [
                {
                    "id": "c1",
                    "name": "Discount",
                    "kind": "concept",
                    "definition": "d",
                    "surface_terms": ["discount"],
                    "citations": [CIT],
                    "prerequisites": [],
                }
            ]
        }
    )
    assert cm.by_id()["c1"].name == "Discount"


def test_lesson_all_citations_walks_every_place() -> None:
    lesson = Lesson.model_validate(json.loads(Path("tests/fixtures/minimal_lesson.json").read_text()))
    places = [where for where, _ in lesson.all_citations()]
    assert "steps[0].segments[0]" in places
    assert "steps[0].claims[0]" in places
    assert "questions[0]" in places


def test_token_estimate() -> None:
    assert estimate("") == 0
    assert estimate("abcd" * 10) == 10


def test_exported_schema_is_up_to_date(tmp_path: Path) -> None:
    assert main(["schema", "--out", str(tmp_path)]) == 0
    for name in ("lesson.schema.json", "concepts.schema.json"):
        assert (tmp_path / name).read_text() == Path("schema", name).read_text(), (
            f"schema/{name} is stale: run `make schema`"
        )


def test_glossary_entries_say_where_their_definition_comes_from() -> None:
    import pytest
    from pydantic import ValidationError

    from explain_this.models import GlossaryEntry

    cite = {"unit_id": "u", "quote": "a quote here"}
    assert GlossaryEntry(term="JSON", definition="A text format for data.", source="general").citations == []
    with pytest.raises(ValidationError, match="needs citations"):
        GlossaryEntry(term="cache", definition="Saved answers.", source="code")
    with pytest.raises(ValidationError, match="no citations"):
        GlossaryEntry(term="JSON", definition="A format.", source="general", citations=[cite])  # type: ignore[list-item]
    with pytest.raises(ValidationError, match="needs concept_id"):
        GlossaryEntry(term="Discount rule", definition="Caps discounts.", source="concept")
