"""Bugs a code review found, one test each."""

import copy
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from explain_this.adapters.code import CodeAdapter
from explain_this.adapters.git import WORKTREE, file_changed_since, head_sha
from explain_this.cli import main
from explain_this.models import Check, ConceptMap
from explain_this.retrieval import StepQuery, select_units
from explain_this.store.db import open_store
from explain_this.store.queries import edges_of, node_by_key
from explain_this.tokens import estimate
from explain_this.verify import VerifyContext, verify
from explain_this.verify.runners import run_check
from tests.lesson_factory import make_store_and_lesson
from tests.platforms import runs_a_check
from tests.repo_builder import _git, build_repo  # pyright: ignore[reportPrivateUsage]


def commit(repo: Path, msg: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg, date="2026-01-07T00:00:00Z")


def empty_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")
    commit(repo, "c1")
    return repo


def factory(tmp_path: Path) -> tuple[Path, Any, Any, VerifyContext]:
    repo, conn, base, concepts = make_store_and_lesson(tmp_path)
    ctx = VerifyContext(store=conn, concepts=ConceptMap.model_validate(concepts), repo=repo, run_checks=False)
    return repo, conn, copy.deepcopy(base), ctx


def errors(report: Any) -> set[str]:
    return {f.rule for f in report.findings if f.severity == "error"}


# 1 same-named methods collide in signature comparison
def test_same_named_methods_do_not_collide(tmp_path: Path) -> None:
    src = (
        "class A:\n    def __init__(self):\n        pass\n\n\n"
        "class B:\n    def __init__(self, x):\n        pass\n"
    )
    repo = empty_repo(tmp_path, {"m.py": src})
    (repo / "m.py").write_text(src + "\n", encoding="utf-8")
    commit(repo, "blank line")
    assert CodeAdapter(repo).load(str(repo), open_store(tmp_path / "s.db")).signature_changed == []


# 2 answer_lines accepted pre-change line numbers
def test_answer_lines_must_be_current_lines(tmp_path: Path) -> None:
    _, _, lesson, ctx = factory(tmp_path)
    q = copy.deepcopy(lesson["questions"][0])
    q.update(
        {
            "id": "q2",
            "format": "click_lines",
            "choices": [],
            "answer_key": None,
            "answer_lines": [{"path": "old_notes.py", "start": 1, "end": 1}],
        }
    )
    lesson["questions"].append(q)
    assert "answer_lines" in errors(verify(lesson, ctx))


# 3 check pinned to the base commit when an old-side unit is cited first
@runs_a_check
def test_check_runs_on_new_code_when_old_unit_is_cited_first(tmp_path: Path) -> None:
    _, conn, lesson, ctx = factory(tmp_path)
    old = conn.execute(
        "SELECT key, body FROM nodes WHERE kind='hunk' AND path='shop/checkout.py' "
        "AND json_extract(attrs,'$.side')='old' AND body LIKE '%def checkout%'"
    ).fetchone()
    q = lesson["questions"][0]
    q["citations"] = [{"unit_id": old[0], "quote": "def checkout(cart: Cart) -> int:"}, *q["citations"]]
    q["check"] = {
        "language": "python",
        "code": "import inspect, os\nfrom shop.checkout import checkout\n"
        "assert 'discount_percent' in inspect.signature(checkout).parameters\n"
        "from shop.pricing import apply_discount\n"
        "try:\n    apply_discount(1000, 60)\n    got = 'b'\nexcept ValueError:\n    got = 'a'\n"
        "assert got == os.environ['EXPLAIN_ANSWER']\n",
    }
    ctx.run_checks = True
    report = verify(lesson, ctx)
    assert report.verified_questions == {"q1"}, report.findings


# 4 a concept introduced twice is positioned at its FIRST introduction
def test_concept_revisited_later_uses_first_introduction(tmp_path: Path) -> None:
    _, _, lesson, ctx = factory(tmp_path)
    revisit = copy.deepcopy(lesson["steps"][0])
    revisit["id"] = "s3"
    lesson["steps"].append(revisit)
    assert verify(lesson, ctx).passed


def test_prerequisite_taught_after_first_introduction_fails(tmp_path: Path) -> None:
    _, _, lesson, ctx = factory(tmp_path)
    early = copy.deepcopy(lesson["steps"][1])
    early.update({"id": "s0", "uses": []})
    lesson["steps"].insert(0, early)
    assert "ordering" in errors(verify(lesson, ctx))


# 5 pre-question checks never ran
@runs_a_check
def test_pre_question_checks_are_run(tmp_path: Path) -> None:
    _, _, lesson, ctx = factory(tmp_path)
    pq = copy.deepcopy(lesson["questions"][0])
    pq.update(
        {"id": "p1", "type": "predict", "check": {"language": "python", "code": "raise SystemExit(1)\n"}}
    )
    lesson["pre_questions"] = [pq]
    ctx.run_checks = True
    assert "answer_keys" in errors(verify(lesson, ctx))


# 6 a one-blank-line change was dropped
def test_blank_line_change_is_a_hunk(tmp_path: Path) -> None:
    repo = empty_repo(tmp_path, {"a.py": "x = 1\ny = 2\n"})
    (repo / "a.py").write_text("x = 1\n\ny = 2\n", encoding="utf-8")
    commit(repo, "blank")
    assert CodeAdapter(repo).load(str(repo), open_store(tmp_path / "s.db")).hunks


# 7 a tracked file that becomes unreadable keeps stale nodes
def test_file_that_becomes_binary_loses_its_nodes(tmp_path: Path) -> None:
    repo = empty_repo(tmp_path, {"big.py": "def old_api():\n    return 1\n", "a.py": "A = 1\n"})
    conn = open_store(tmp_path / "s.db")
    CodeAdapter(repo).load(str(repo), conn)
    (repo / "big.py").write_bytes(b"\x00binary now\n")
    commit(repo, "binary")
    CodeAdapter(repo).load(str(repo), conn)
    assert conn.execute("SELECT count(*) FROM nodes WHERE key LIKE 'big.py::old_api%'").fetchone()[0] == 0


# 8 glob characters in paths
def test_bracket_paths_are_literal(tmp_path: Path) -> None:
    repo = empty_repo(tmp_path, {"app/[id]/page.py": "A = 1\n", "app/i/page.py": "B = 1\n"})
    sha = head_sha(repo)
    assert sha
    (repo / "app/i/page.py").write_text("B = 2\n", encoding="utf-8")
    assert not file_changed_since(repo, "app/[id]/page.py", sha)


# 9 wrapped signatures
def test_wrapped_signature_change_is_detected(tmp_path: Path) -> None:
    repo = empty_repo(tmp_path, {"f.py": "def f(\n    a,\n):\n    return a\n"})
    (repo / "f.py").write_text("def f(\n    a, b,\n):\n    return a\n", encoding="utf-8")
    commit(repo, "param")
    assert CodeAdapter(repo).load(str(repo), open_store(tmp_path / "s.db")).signature_changed


# 10 python checks use the target repo's environment
@runs_a_check
def test_python_check_uses_the_repos_virtualenv(tmp_path: Path) -> None:
    repo = empty_repo(tmp_path, {"a.py": "A = 1\n", ".gitignore": ".venv/\n"})
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(repo / ".venv")], check=True)
    site = next((repo / ".venv" / "lib").glob("python*/site-packages"))
    (site / "only_in_repo_env.py").write_text("VALUE = 7\n")
    sha = head_sha(repo)
    assert sha
    check = Check(language="python", code="import only_in_repo_env\nassert only_in_repo_env.VALUE == 7\n")
    assert run_check(repo, sha, check, None, {}).status == "pass"


# 11 snapshot needs no git identity
@runs_a_check
def test_worktree_snapshot_needs_no_git_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = build_repo("py_shop", tmp_path)
    (repo / "shop" / "extra.py").write_text("BONUS = 5\n", encoding="utf-8")
    for k, v in {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "user.useConfigOnly",
        "GIT_CONFIG_VALUE_0": "true",
    }.items():
        monkeypatch.setenv(k, v)
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(k, raising=False)
    check = Check(language="python", code="from shop.extra import BONUS\nassert BONUS == 5\n")
    res = run_check(repo, WORKTREE, check, None, {})
    assert res.status == "pass", res.output


# 12 inspect from a subdirectory
def test_inspect_from_subdirectory_finds_the_project(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = build_repo("py_shop", tmp_path)
    assert main(["adapt", "--repo", str(repo)]) == 0
    capsys.readouterr()
    assert main(["inspect", "--repo", str(repo / "shop")]) == 0
    assert "nodes: 0" not in capsys.readouterr().out


# 13 mandatory slots are crowded out by the budget
def test_mandatory_caller_survives_a_tight_budget(tmp_path: Path) -> None:
    _, conn, _, _ = factory(tmp_path)
    target = str(
        conn.execute("SELECT key FROM nodes WHERE key LIKE 'shop/checkout.py::checkout@%'").fetchone()[0]
    )
    body = node_by_key(conn, target)
    assert body is not None
    sel = select_units(
        conn,
        StepQuery(step_id="s", goal="checkout", target_keys=[target]),
        budget_tokens=estimate(str(body["body"])) + 1,
    )
    assert "caller (signature changed)" in {p.reason for p in sel.items}


# 14 relative imports
def test_relative_imports_resolve(tmp_path: Path) -> None:
    files = {
        "pkg/__init__.py": "",
        "pkg/models.py": "class Base:\n    pass\n",
        "pkg/checkout.py": "from .models import Base\n\n\nclass Special(Base):\n    pass\n",
    }
    repo = empty_repo(tmp_path, files)
    conn = open_store(tmp_path / "s.db")
    CodeAdapter(repo, "HEAD..HEAD").load(str(repo), conn)
    src, dst = node_by_key(conn, "file:pkg/checkout.py"), node_by_key(conn, "file:pkg/models.py")
    assert src is not None and dst is not None
    assert (src["id"], dst["id"], "imports") in edges_of(conn, [src["id"]], ["imports"], "out")


# 15 figure and concept-map citations are checked
def test_figure_and_concept_citations_are_verified(tmp_path: Path) -> None:
    _, _, lesson, ctx = factory(tmp_path)
    lesson["steps"][0]["figure"] = {"unit_id": "nope", "caption": "c"}
    assert "citations" in errors(verify(lesson, ctx))
    _, _, lesson, ctx = factory(tmp_path / "b")
    assert ctx.concepts is not None
    bad = ctx.concepts.model_dump()
    bad["concepts"][0]["citations"][0]["quote"] = "not in the unit"
    ctx.concepts = ConceptMap.model_validate(bad)
    assert "citations" in errors(verify(lesson, ctx))
