import json
from pathlib import Path

from explain_this.config import STAGES, PipelineConfig
from explain_this.llm import Caller
from explain_this.models import ConceptMap
from explain_this.paths import store_path
from explain_this.pipeline.glossary import concept_entries, write_glossary
from explain_this.pipeline.intake import Brief
from explain_this.pipeline.run import run_lesson
from tests.model_fakes import ScriptedAsker
from tests.pipeline_fakes import APPLY, RAISE, cite, concepts_json, py_shop, review_reply, route, steps_for
from tests.test_build import payload
from tests.test_run import setup

BRIEF = Brief("understand", "new", 6)


def test_taught_concepts_are_entries_with_their_terms_as_aliases(tmp_path: Path) -> None:
    _, _, conn = py_shop(tmp_path)
    [entry] = concept_entries(ConceptMap.model_validate_json(concepts_json(conn)), ["discount_rule"])
    assert (entry.term, entry.source, entry.concept_id) == ("Discount rule", "concept", "discount_rule")
    assert entry.aliases == ["apply_discount"] and entry.citations


def test_model_terms_are_cited_or_general_and_bad_citations_are_dropped(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    reply = {
        "terms": [
            {
                "term": "ValueError",
                "definition": "The error raised for a bad discount.",
                "citations": [cite(conn, APPLY, RAISE)],
            },
            {"term": "cents", "definition": "Hundredths of a currency unit.", "citations": []},
            {
                "term": "cap",
                "definition": "Made up.",
                "citations": [{"unit_id": "nope", "quote": "not a real unit"}],
            },
            {"term": "discount rule", "definition": "Duplicate of a concept.", "citations": []},
        ]
    }
    asker = ScriptedAsker({"glossary": [json.dumps(reply)], "review": [review_reply]})
    cmap = ConceptMap.model_validate_json(concepts_json(conn))
    entries, notes = write_glossary(
        Caller(asker, sp, PipelineConfig()), conn, BRIEF, steps_for(conn), cmap, ["cents"], 6000
    )
    by_term = {e.term: e for e in entries}
    assert by_term["ValueError"].source == "code" and by_term["cents"].source == "general"
    assert "cap" not in by_term and any(
        n.startswith("glossary: dropped 'cap': unit 'nope' does not exist") for n in notes
    )
    assert by_term["Discount rule"].source == "concept" and "discount rule" not in by_term
    user = asker.asks[0].user
    assert (
        "# Terms to define if the learner may not know them" in user and "cents" in user.split("# Terms")[1]
    )


def test_the_run_puts_a_glossary_in_the_lesson(tmp_path: Path) -> None:
    repo, intake, scope, cfg, conn = setup(tmp_path)
    asker = ScriptedAsker({s: [route(conn)] for s in STAGES})
    lesson = payload(
        run_lesson(intake, scope, Caller(asker, store_path(repo), cfg.pipeline), cfg, out=lambda _: None)
    )["lesson"]
    terms = {e["term"] for e in lesson["glossary"]}
    assert {"Discount rule", "Discounted checkout"} <= terms and asker.count("glossary") == 1


def glossary_of(tmp_path: Path, terms: list[dict[str, object]], verdict: str = "supported") -> tuple:  # type: ignore[type-arg]
    _, sp, conn = py_shop(tmp_path)
    asker = ScriptedAsker(
        {"glossary": [json.dumps({"terms": terms})], "review": [lambda a: review_reply(a, verdict)]}
    )
    cmap = ConceptMap.model_validate_json(concepts_json(conn))
    entries, notes = write_glossary(
        Caller(asker, sp, PipelineConfig()), conn, BRIEF, steps_for(conn), cmap, [], 6000
    )
    return {e.term: e for e in entries}, notes, asker, conn


def test_an_identifier_is_never_a_general_definition(tmp_path: Path) -> None:
    """Final review 3: a name from this code, defined without a citation, would be a made-up fact shown as
    general knowledge."""
    terms = [{"term": "MAX_DISCOUNT_PERCENT", "definition": "The largest discount.", "citations": []}]
    by_term, notes, _, _ = glossary_of(tmp_path, terms)
    assert "MAX_DISCOUNT_PERCENT" not in by_term
    assert "glossary: dropped 'MAX_DISCOUNT_PERCENT': names this code but cites nothing" in notes


def test_code_definitions_are_reviewed_against_their_citations(tmp_path: Path) -> None:
    """Final review 3: a cited definition must say what the quote shows, not just quote something real."""
    _, _, conn = py_shop(tmp_path / "x")
    terms = [
        {"term": "ValueError", "definition": "Clamps the discount.", "citations": [cite(conn, APPLY, RAISE)]}
    ]
    by_term, notes, asker, _ = glossary_of(tmp_path, terms, "wrong")
    assert "ValueError" not in by_term and "glossary: dropped 'ValueError': wrong: checked" in notes
    review = next(a.user for a in asker.asks if a.stage == "review")
    assert "claim 1: ValueError: Clamps the discount." in review and "# Source units" in review


def test_a_failing_glossary_keeps_the_taught_concepts(tmp_path: Path) -> None:
    """Final review 2: the glossary is additive; a model error leaves the concept entries and a note."""
    repo, intake, scope, cfg, conn = setup(tmp_path)
    base = route(conn)
    asker = ScriptedAsker({s: [lambda a: "not json" if a.stage == "glossary" else base(a)] for s in STAGES})
    lines: list[str] = []
    folder = run_lesson(intake, scope, Caller(asker, store_path(repo), cfg.pipeline), cfg, out=lines.append)
    assert {e["term"] for e in payload(folder)["lesson"]["glossary"]} == {
        "Discount rule",
        "Discounted checkout",
    }
    assert any("note: glossary: only the taught concepts:" in line for line in lines)
