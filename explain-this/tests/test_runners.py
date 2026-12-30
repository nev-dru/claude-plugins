import shutil
import subprocess
from pathlib import Path

import pytest

from explain_this.adapters.git import head_sha
from explain_this.models import Check
from explain_this.verify.runners import detect_runner, run_check
from tests.platforms import runs_a_check
from tests.repo_builder import build_repo


def test_detect_runner(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    assert detect_runner(repo, "python", {}) == "python"
    assert detect_runner(repo, "ruby", {}) is None
    assert detect_runner(repo, "ruby", {"ruby": "ruby {file}"}) == "custom:ruby {file}"


@runs_a_check
def test_python_check_passes_and_fails_without_touching_worktree(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    sha = head_sha(repo)
    assert sha
    ok = run_check(
        repo,
        sha,
        Check(
            language="python",
            code=("from shop.pricing import apply_discount\nassert apply_discount(1000, 10) == 900\n"),
        ),
        None,
        {},
    )
    assert ok.status == "pass", ok.output
    bad = run_check(
        repo,
        sha,
        Check(
            language="python",
            code=("from shop.pricing import apply_discount\nassert apply_discount(1000, 10) == 1\n"),
        ),
        None,
        {},
    )
    assert bad.status == "fail"
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
    assert status == ""
    listed = subprocess.run(["git", "worktree", "list"], cwd=repo, capture_output=True, text=True).stdout
    assert len(listed.strip().splitlines()) == 1


@runs_a_check
def test_timeout_is_an_error(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    sha = head_sha(repo)
    assert sha
    res = run_check(repo, sha, Check(language="python", code="while True:\n    pass\n"), None, {}, timeout=2)
    assert res.status == "error" and "timed out" in res.output


def test_no_runner(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    sha = head_sha(repo)
    assert sha
    assert run_check(repo, sha, Check(language="ruby", code="1"), None, {}).status == "no_runner"


@pytest.mark.skipif(shutil.which("go") is None, reason="go toolchain not installed")
@runs_a_check
def test_go_check(tmp_path: Path) -> None:
    repo = build_repo("go_shop", tmp_path)
    sha = head_sha(repo)
    assert sha
    code = (
        'package shop\n\nimport "testing"\n\nfunc TestExplainCheck(t *testing.T) {\n'
        "\tgot, _ := ApplyDiscount(1000, 10)\n\tif got != 900 {\n\t\tt.Fatal(got)\n\t}\n}\n"
    )
    assert run_check(repo, sha, Check(language="go", code=code), "discount.go", {}).status == "pass"
