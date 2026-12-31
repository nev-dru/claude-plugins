import copy
from pathlib import Path
from typing import Any

import pytest

from explain_this.models import Citation, ConceptMap
from explain_this.verify import VerifyContext, verify
from explain_this.verify.core_rules import citation_problem, mentions
from tests.lesson_factory import make_store_and_lesson


def run(tmp_path: Path, mutate: Any = None, mutate_concepts: Any = None):  # type: ignore[no-untyped-def]
    _, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    lesson, concepts = copy.deepcopy(lesson), copy.deepcopy(concepts)
    if mutate:
        mutate(lesson)
    if mutate_concepts:
        mutate_concepts(concepts)
    ctx = VerifyContext(store=conn, concepts=ConceptMap.model_validate(concepts), run_checks=False)
    return verify(lesson, ctx)


def rules(report) -> set[str]:  # type: ignore[no-untyped-def]
    return {f.rule for f in report.findings if f.severity == "error"}


def test_good_lesson_passes(tmp_path: Path) -> None:
    report = run(tmp_path)
    assert report.passed, report.findings


def test_schema_error_is_reported_not_raised(tmp_path: Path) -> None:
    report = run(tmp_path, lambda ld: ld["steps"][0].pop("segments"))
    assert rules(report) == {"schema"}


def test_quote_not_in_unit_fails(tmp_path: Path) -> None:
    def m(ld):  # type: ignore[no-untyped-def]
        ld["steps"][0]["claims"][0]["citations"][0]["quote"] = "raise KeyError"

    assert "citations" in rules(run(tmp_path, m))


def test_unknown_unit_fails(tmp_path: Path) -> None:
    def m(ld):  # type: ignore[no-untyped-def]
        ld["steps"][0]["segments"][0]["target"][0]["unit_id"] = "nope.py@x:L1-2"

    assert "citations" in rules(run(tmp_path, m))


def test_uncited_claim_fails(tmp_path: Path) -> None:
    def m(ld):  # type: ignore[no-untyped-def]
        ld["steps"][0]["claims"][0]["citations"] = []

    assert "citations" in rules(run(tmp_path, m))


def test_background_not_allowed_in_code_mode(tmp_path: Path) -> None:
    def m(ld):  # type: ignore[no-untyped-def]
        ld["steps"][0]["claims"].append(
            {"text": "Discounts are common.", "citations": [], "confidence": "background"}
        )

    [found] = [f for f in run(tmp_path, m).findings if f.rule == "background"]
    assert found.severity == "error"
    # A reported flaw: "a leftover learn-a-topic mode string", for a mode no command has.
    assert (
        found.message
        == "background knowledge has no place in a lesson about code: cite the lines that show it"
    )


def test_misordered_steps_fail(tmp_path: Path) -> None:
    def m(ld):  # type: ignore[no-untyped-def]
        ld["steps"].reverse()

    found = rules(run(tmp_path, m))
    assert "ordering" in found and "surface_terms" in found


def test_known_concept_may_be_used_without_teaching(tmp_path: Path) -> None:
    def m(ld):  # type: ignore[no-untyped-def]
        ld["known_concepts"] = ["discount_rule"]
        ld["steps"] = [ld["steps"][1]]
        ld["steps"][0]["uses"] = ["discount_rule"]
        ld["questions"][0]["concepts"] = ["checkout_discount"]

    assert run(tmp_path, m).passed


def test_question_on_untaught_concept_fails(tmp_path: Path) -> None:
    def m(ld):  # type: ignore[no-untyped-def]
        ld["questions"][0]["concepts"] = ["never_taught"]

    assert "ordering" in rules(run(tmp_path, m))


def test_concept_cycle_fails(tmp_path: Path) -> None:
    def mc(c):  # type: ignore[no-untyped-def]
        c["concepts"][0]["prerequisites"] = [{"concept_id": "checkout_discount", "origin": "inferred"}]

    assert "concept_cycles" in rules(run(tmp_path, mutate_concepts=mc))


def test_term_used_before_introduction_fails(tmp_path: Path) -> None:
    def m(ld):  # type: ignore[no-untyped-def]
        ld["steps"][0]["segments"][0]["text"] = (
            "Apply discount will later take a discount percent from checkout."
        )

    assert "surface_terms" in rules(run(tmp_path, m))


def test_report_to_dict(tmp_path: Path) -> None:
    d = run(tmp_path).to_dict()
    findings = d["findings"]
    assert d["passed"] is True and isinstance(findings, list)
    assert all(f["severity"] == "warning" for f in findings)


def test_citation_problems(tmp_path: Path) -> None:
    _, conn, _, _ = make_store_and_lesson(tmp_path)
    apply = conn.execute(
        "SELECT key FROM nodes WHERE key LIKE 'shop/pricing.py::apply_discount@%'"
    ).fetchone()[0]

    def problem(quote: str, unit: str = apply) -> str | None:
        return citation_problem(conn, Citation(unit_id=unit, quote=quote))

    assert problem('raise ValueError("discount out of range")') is None
    assert "appears 3 times" in str(problem("total_cents"))
    assert "too short" in str(problem("-> int:"))
    assert "not found verbatim" in str(problem("raise KeyError"))
    assert "does not exist" in str(problem("anything at all", "nope.py@x:L1-2"))


def test_a_short_unit_can_be_cited_whole(tmp_path: Path) -> None:
    """`MAX = 5` is under the quote minimum but still one exact place."""
    _, conn, _, _ = make_store_and_lesson(tmp_path)
    key = conn.execute("SELECT key FROM nodes WHERE key LIKE 'shop/pricing.py::apply_discount@%'").fetchone()[
        0
    ]
    conn.execute("UPDATE nodes SET body = ? WHERE key = ?", ("MAX = 5\n", key))
    assert citation_problem(conn, Citation(unit_id=key, quote="MAX = 5")) is None
    assert "too short" in str(citation_problem(conn, Citation(unit_id=key, quote="MAX")))


def test_ambiguous_quote_fails_verification(tmp_path: Path) -> None:
    def m(ld):  # type: ignore[no-untyped-def]
        ld["steps"][0]["segments"][0]["target"][0]["quote"] = "total_cents"

    report = run(tmp_path, m)
    assert any(f.rule == "citations" and "appears" in f.message for f in report.findings)


def test_mentions_whole_words_only() -> None:
    assert mentions("Call apply_discount() now", ["apply_discount", "discount", "apply"]) == [
        "apply_discount"
    ]
    assert mentions("", ["x"]) == [] and mentions("x", [" "]) == []


def test_a_term_shared_with_an_already_introduced_concept_is_allowed(tmp_path: Path) -> None:
    def m(cs):  # type: ignore[no-untyped-def]
        cs["concepts"][1]["surface_terms"].append("apply_discount")  # also step 1's own term

    assert "surface_terms" not in rules(run(tmp_path, mutate_concepts=m))


def test_question_ids_must_be_unique_across_both_lists(tmp_path: Path) -> None:
    """Pre-questions are asked again under their own id, so a shared id mixes answers."""

    def m(ld):  # type: ignore[no-untyped-def]
        ld["pre_questions"] = [copy.deepcopy(ld["questions"][0])]  # same id, as a pre-question

    report = run(tmp_path, m)
    dup = [f for f in report.findings if f.rule == "question_ids"]
    assert dup and dup[0].severity == "error" and dup[0].where == "questions[0]"


@pytest.mark.parametrize(
    ("kind", "at", "introduces", "allowed"),
    [
        ("overview", 0, [], True),
        ("concept", 0, [], False),
        # A reported flaw: "overview steps skip the early-terms check". Only the opening one may.
        ("overview", 1, [], False),
        ("overview", 0, ["discount_rule"], False),
    ],
)
def test_only_the_opening_big_picture_may_name_later_concepts(
    tmp_path: Path, kind: str, at: int, introduces: list[str], allowed: bool
) -> None:
    def add_step(ld):  # type: ignore[no-untyped-def]
        step = copy.deepcopy(ld["steps"][0])
        step.update({"id": "s0", "kind": kind, "introduces": introduces, "key_terms": [], "claims": []})
        step["segments"] = [dict(step["segments"][0], text="Later you'll meet the zebra rule.")]
        ld["steps"].insert(at, step)
        ld["overview"]["step_titles"].insert(at, step["title"])

    def zebra(cd):  # type: ignore[no-untyped-def]
        cd["concepts"][-1]["surface_terms"] = ["zebra rule"]  # the concept the last step introduces

    assert ("surface_terms" not in rules(run(tmp_path, add_step, zebra))) is allowed
