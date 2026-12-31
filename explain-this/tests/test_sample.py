"""The sample lesson the player's tests open. Intent: a lesson is refused unless its citations match the code
of its commit and its answer keys match what that code does."""

from pathlib import Path

from explain_this.adapters.code import CodeAdapter
from explain_this.store.db import open_store
from explain_this.verify import VerifyContext, verify
from tests.platforms import runs_a_check
from tests.repo_builder import build_repo
from tests.sample import REPO, sample_concepts, sample_lesson


@runs_a_check
def test_sample_lesson_verifies_against_its_commit(tmp_path: Path) -> None:
    repo = build_repo(REPO, tmp_path)
    conn = open_store(tmp_path / "s.db")
    CodeAdapter(repo).load(str(repo), conn)
    ctx = VerifyContext(store=conn, concepts=sample_concepts(), repo=repo, run_checks=True)
    report = verify(sample_lesson(), ctx)
    errors = [f for f in report.findings if f.severity == "error"]
    assert report.passed, errors
    assert report.verified_questions == {"q-trace"}
