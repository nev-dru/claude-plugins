import copy
from pathlib import Path
from typing import Any

from explain_this.cli import main
from explain_this.models import ConceptMap
from explain_this.verify import VerifyContext, verify
from tests.lesson_factory import make_store_and_lesson
from tests.platforms import runs_a_check

GOOD_CHECK = {  # classifies the behaviour into a choice id and compares it with the key under test
    "language": "python",
    "code": "import os\nfrom shop.pricing import apply_discount\n"
    "try:\n    apply_discount(1000, 60)\n    got = 'b'\nexcept ValueError:\n    got = 'a'\n"
    "assert got == os.environ['EXPLAIN_ANSWER'], got\n",
}


def ctx_for(tmp_path: Path, run_checks: bool = True) -> tuple[Path, VerifyContext, Any]:
    repo, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    ctx = VerifyContext(
        store=conn, concepts=ConceptMap.model_validate(concepts), repo=repo, run_checks=run_checks
    )
    return repo, ctx, copy.deepcopy(lesson)


@runs_a_check
def test_passing_check_marks_question_verified(tmp_path: Path) -> None:
    _, ctx, lesson = ctx_for(tmp_path)
    lesson["questions"][0]["check"] = GOOD_CHECK
    report = verify(lesson, ctx)
    assert report.passed, report.findings
    assert report.verified_questions == {"q1"}


@runs_a_check
def test_failing_check_is_an_error(tmp_path: Path) -> None:
    _, ctx, lesson = ctx_for(tmp_path)
    lesson["questions"][0]["check"] = {"language": "python", "code": "raise SystemExit(1)\n"}
    report = verify(lesson, ctx)
    assert not report.passed and {f.rule for f in report.findings} >= {"answer_keys"}


@runs_a_check
def test_check_that_ignores_the_answer_key_is_an_error(tmp_path: Path) -> None:
    """A check that passes whatever the key says proves nothing about the key."""
    _, ctx, lesson = ctx_for(tmp_path)
    lesson["questions"][0]["check"] = {
        "language": "python",
        "code": "from shop.pricing import apply_discount\nassert apply_discount(1000, 10) == 900\n",
    }
    report = verify(lesson, ctx)
    assert not report.passed and report.verified_questions == set()
    assert any("wrong answer" in f.message for f in report.findings if f.rule == "answer_keys")


@runs_a_check
def test_wrong_answer_key_fails_its_check(tmp_path: Path) -> None:
    _, ctx, lesson = ctx_for(tmp_path)
    q = lesson["questions"][0]
    q["check"] = GOOD_CHECK
    q["answer_key"] = "b"
    q["choices"][0]["why_wrong"] = "x"
    q["choices"][1].pop("why_wrong")
    report = verify(lesson, ctx)
    assert not report.passed and report.verified_questions == set()


def test_what_breaks_without_check_warns(tmp_path: Path) -> None:
    _, ctx, lesson = ctx_for(tmp_path)
    report = verify(lesson, ctx)
    assert report.passed
    assert any(f.rule == "answer_keys" and f.severity == "warning" for f in report.findings)


def test_stale_when_cited_file_changes(tmp_path: Path) -> None:
    repo, ctx, lesson = ctx_for(tmp_path, run_checks=False)
    (repo / "shop" / "pricing.py").write_text("# changed\n", encoding="utf-8")
    report = verify(lesson, ctx)
    assert report.stale and report.passed
    assert any(f.rule == "staleness" for f in report.findings)


def test_verify_cli(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    import json

    repo, _conn, lesson, concepts = make_store_and_lesson(tmp_path)
    (tmp_path / "lesson.json").write_text(json.dumps(lesson))
    (tmp_path / "concepts.json").write_text(json.dumps(concepts))
    assert main(["adapt", "--repo", str(repo)]) == 0  # fills the project store under EXPLAIN_THIS_HOME
    code = main(["verify", str(tmp_path / "lesson.json"), "--repo", str(repo), "--no-run"])
    out = capsys.readouterr().out
    assert code == 0 and "PASS" in out
