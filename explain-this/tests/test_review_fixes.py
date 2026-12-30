"""Bugs a code review found, one test each."""

import copy
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from explain_this.adapters.code import CodeAdapter
from explain_this.adapters.git import WORKTREE, head_sha
from explain_this.models import Check, ConceptMap
from explain_this.store.db import open_store
from explain_this.verify import VerifyContext, verify
from explain_this.verify.code_rules import _pin  # pyright: ignore[reportPrivateUsage]
from explain_this.verify.runners import run_check
from tests.lesson_factory import make_store_and_lesson
from tests.platforms import runs_a_check
from tests.repo_builder import _git, build_repo  # pyright: ignore[reportPrivateUsage]


def _commit(repo: Path, msg: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg, date="2026-01-05T00:00:00Z")


# C1 -------------------------------------------------------------------------------------------
@pytest.mark.skipif(shutil.which("go") is None, reason="go toolchain not installed")
@runs_a_check
def test_go_check_that_runs_no_test_is_not_a_pass(tmp_path: Path) -> None:
    repo = build_repo("go_shop", tmp_path)
    sha = head_sha(repo)
    assert sha
    code = (
        'package shop\n\nimport "testing"\n\nfunc TestSomethingElse(t *testing.T) {\n\tt.Fatal("wrong")\n}\n'
    )
    assert run_check(repo, sha, Check(language="go", code=code), "discount.go", {}).status == "error"


# C2 -------------------------------------------------------------------------------------------
@runs_a_check
def test_uncommitted_pins_run_against_the_worktree_including_untracked(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    pricing = repo / "shop" / "pricing.py"
    pricing.write_text(pricing.read_text().replace("= 50", "= 70"), encoding="utf-8")
    (repo / "shop" / "extra.py").write_text("BONUS = 5\n", encoding="utf-8")
    check = Check(
        language="python",
        code=(
            "from shop.pricing import apply_discount\nfrom shop.extra import BONUS\n"
            "assert apply_discount(1000, 60) == 400 and BONUS == 5\n"
        ),
    )
    assert run_check(repo, WORKTREE, check, None, {}).status == "pass"
    assert subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout


def test_pin_for_worktree_units_is_worktree(tmp_path: Path) -> None:
    _, conn, _, _ = make_store_and_lesson(tmp_path)
    assert _pin(VerifyContext(store=conn), "wt-1234abcd") == WORKTREE


# I3 -------------------------------------------------------------------------------------------
def test_quoted_paths_and_sql_comment_deletions_keep_their_hunks(tmp_path: Path) -> None:
    repo = build_repo("sql_cfg", tmp_path)
    (repo / 'say "hi".py').write_text("A = 1\n", encoding="utf-8")
    (repo / "tab\there.py").write_text("B = 2\n", encoding="utf-8")
    (repo / "s.sql").write_text("-- a\nSELECT 1;\n-- b\nSELECT 2;\n-- c\n", encoding="utf-8")
    _commit(repo, "add")
    (repo / 'say "hi".py').write_text("A = 10\n", encoding="utf-8")
    (repo / "tab\there.py").write_text("B = 20\n", encoding="utf-8")
    (repo / "s.sql").write_text("SELECT 1;\nSELECT 2;\n", encoding="utf-8")
    _commit(repo, "edit")
    report = CodeAdapter(repo).load(str(repo), open_store(tmp_path / "s.db"))
    paths = {k.split("@")[0] for k in report.hunks}
    assert {'say "hi".py', "tab\there.py"} <= paths
    assert len([k for k in report.hunks if k.startswith("s.sql@")]) == 3


# I4 -------------------------------------------------------------------------------------------
def test_hunk_lines_count_only_newlines(tmp_path: Path) -> None:
    repo = build_repo("sql_cfg", tmp_path)
    (repo / "ff.py").write_text("x = 1\n\fy = 2\nw = 3\nz = 4\n", encoding="utf-8")
    _commit(repo, "ff")
    (repo / "ff.py").write_text("x = 1\n\fy = 2\nw = 3\nz = 40\n", encoding="utf-8")
    _commit(repo, "edit ff")
    conn = open_store(tmp_path / "s.db")
    report = CodeAdapter(repo).load(str(repo), conn)
    key = next(k for k in report.hunks if k.startswith("ff.py@") and k.endswith(":L4-4"))
    assert conn.execute("SELECT body FROM nodes WHERE key = ?", (key,)).fetchone()[0] == "z = 40\n"


# I5 + I6 ----------------------------------------------------------------------------------------
def _lesson_citing(tmp_path: Path, key: str, quote: str) -> tuple[VerifyContext, Any]:
    repo, conn, base, concepts = make_store_and_lesson(tmp_path)
    lesson: Any = copy.deepcopy(base)
    lesson["steps"][0]["claims"].append(
        {
            "text": "Before, checkout had no discount.",
            "citations": [{"unit_id": key, "quote": quote}],
            "confidence": "checked_against_source",
        }
    )
    ctx = VerifyContext(store=conn, concepts=ConceptMap.model_validate(concepts), repo=repo, run_checks=False)
    return ctx, lesson


def test_replacement_hunks_have_citable_old_side_and_are_not_stale(tmp_path: Path) -> None:
    _, conn, _, _ = make_store_and_lesson(tmp_path / "probe")
    old = conn.execute(
        "SELECT key FROM nodes WHERE kind = 'hunk' AND path = 'shop/checkout.py' "
        "AND json_extract(attrs, '$.side') = 'old' AND body LIKE '%def checkout(cart: Cart) -> int:%'"
    ).fetchone()
    assert old is not None
    ctx, lesson = _lesson_citing(tmp_path / "real", str(old[0]), "def checkout(cart: Cart) -> int:")
    report = verify(lesson, ctx)
    assert report.passed and not report.stale, report.findings


# I7 -------------------------------------------------------------------------------------------
def test_readapt_drops_old_hunks_and_untracked_sources(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    conn = open_store(tmp_path / "s.db")
    CodeAdapter(repo).load(str(repo), conn)
    (repo / "shop" / "api.py").unlink()
    (repo / "shop" / "models.py").write_text((repo / "shop" / "models.py").read_text() + "\nX = 1\n")
    _commit(repo, "drop api")
    CodeAdapter(repo).load(str(repo), conn)
    assert (
        conn.execute("SELECT count(*) FROM nodes WHERE kind='hunk' AND path='shop/pricing.py'").fetchone()[0]
        == 0
    )
    assert conn.execute("SELECT count(*) FROM sources WHERE uri = 'shop/api.py'").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM nodes WHERE key LIKE 'shop/api.py::%'").fetchone()[0] == 0


# I8 -------------------------------------------------------------------------------------------
def test_verified_by_run_claim_without_a_run_fails(tmp_path: Path) -> None:
    _, conn, base, concepts = make_store_and_lesson(tmp_path)
    lesson: Any = copy.deepcopy(base)
    lesson["steps"][0]["claims"][0]["confidence"] = "verified_by_run"
    ctx = VerifyContext(store=conn, concepts=ConceptMap.model_validate(concepts), run_checks=False)
    assert not verify(lesson, ctx).passed


def test_skipped_checks_are_reported(tmp_path: Path) -> None:
    repo, conn, base, concepts = make_store_and_lesson(tmp_path)
    lesson: Any = copy.deepcopy(base)
    lesson["questions"][0]["check"] = {"language": "python", "code": "pass\n"}
    ctx = VerifyContext(store=conn, concepts=ConceptMap.model_validate(concepts), repo=repo, run_checks=False)
    assert any("skipped" in f.message for f in verify(lesson, ctx).findings)


# Symlinks, worktree failures, answer_lines ----------------------------------------------------------
def test_symlinks_are_not_indexed(tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("AWS_SECRET=hunter2\n")
    repo = build_repo("py_shop", tmp_path / "r")
    os.symlink(secret, repo / "creds.py")
    conn = open_store(tmp_path / "s.db")
    CodeAdapter(repo).load(str(repo), conn)
    assert conn.execute("SELECT count(*) FROM nodes WHERE body LIKE '%hunter2%'").fetchone()[0] == 0


@runs_a_check
def test_worktree_failure_is_a_finding_not_a_crash(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    res = run_check(repo, "deadbeefdead", Check(language="python", code="pass\n"), None, {})
    assert res.status == "error" and "worktree" in res.output


def test_click_lines_answer_must_point_at_indexed_lines(tmp_path: Path) -> None:
    _, conn, base, concepts = make_store_and_lesson(tmp_path)
    lesson: Any = copy.deepcopy(base)
    q = copy.deepcopy(lesson["questions"][0])
    q.update(
        {
            "id": "q2",
            "format": "click_lines",
            "type": "what_breaks",
            "choices": [],
            "answer_key": None,
            "answer_lines": [{"path": "shop/pricing.py", "start": 900, "end": 901}],
        }
    )
    lesson["questions"].append(q)
    ctx = VerifyContext(store=conn, concepts=ConceptMap.model_validate(concepts), run_checks=False)
    assert "answer_lines" in {f.rule for f in verify(lesson, ctx).findings if f.severity == "error"}
    q["answer_lines"] = [{"path": "shop/pricing.py", "start": 7, "end": 8}]
    assert verify(lesson, ctx).passed
