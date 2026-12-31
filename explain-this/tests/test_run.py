"""The lesson pipeline and `explain-this run`, offline. Intent: a lesson is built stage by stage, each
sentence checked against the code it cites; the scope is shown before any model call; a run stops at its
cost limit; and a rerun repeats only the calls that never finished. "Running Explain This on a change of any
size opens one page first, the change map", so the tests that go through the command line answer the map's
two stages before the lesson's."""

import json
import re
import sqlite3
import subprocess
from pathlib import Path

import pytest

from explain_this.claude import ClaudeAsker
from explain_this.cli import main
from explain_this.config import STAGES, Config, PipelineConfig
from explain_this.llm import Ask, Caller
from explain_this.paths import project_dir, store_path
from explain_this.pipeline.intake import Intake, Scope, scope_of
from explain_this.pipeline.run import RunFailedError, run_lesson
from tests.map_fakes import py_shop_route
from tests.model_fakes import CALL_USD, ScriptedAsker, answered_by
from tests.pipeline_fakes import py_shop, review_reply, route, scripted
from tests.platforms import runs_a_check
from tests.test_build import payload


def setup(tmp_path: Path, **pipeline: float) -> tuple[Path, Intake, Scope, Config, sqlite3.Connection]:
    repo, _, conn = py_shop(tmp_path)
    cfg = Config(pipeline=PipelineConfig(**pipeline))  # type: ignore[arg-type]
    return repo, Intake(repo, None, "understand", "somewhat", 6, "discounts"), scope_of(repo, None), cfg, conn


@runs_a_check
def test_run_builds_a_verified_lesson_offline(tmp_path: Path) -> None:
    repo, intake, scope, cfg, conn = setup(tmp_path)
    caller = Caller(scripted(conn), store_path(repo), cfg.pipeline)
    lines: list[str] = []
    folder = run_lesson(intake, scope, caller, cfg, out=lines.append)
    assert any(line.startswith("note: not in this lesson: changes in ") for line in lines), lines
    data = payload(folder)
    assert data["verified_questions"] == ["q1", "q2"]
    assert [s["id"] for s in data["lesson"]["steps"]] == ["s0", "s1", "s2"]
    work = folder / "work"
    for name in (
        "concepts.json",
        "plan.json",
        "steps/01.json",
        "steps/02.json",
        "questions.json",
        "lesson.json",
        "usage.json",
        "verify.json",
    ):
        assert (work / name).exists(), name
    assert json.loads((work / "usage.json").read_text())["totals"]["calls"] == 11
    assert lines[-1].startswith("model: 11 calls (0 cached)")
    hashes, models = conn.execute(
        "SELECT prompt_hashes, models FROM lessons WHERE slug = 'discounts'"
    ).fetchone()
    assert set(json.loads(hashes)) == set(STAGES)
    assert json.loads(models)["write_step"] == "scripted"


def test_run_writes_nothing_into_the_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, intake, scope, cfg, conn = setup(tmp_path)
    monkeypatch.chdir(repo)
    run_lesson(intake, scope, Caller(scripted(conn), store_path(repo), cfg.pipeline), cfg, out=lambda _: None)
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True
    )
    assert status.stdout == ""


def test_rerun_is_served_from_the_cache(tmp_path: Path) -> None:
    repo, intake, scope, cfg, conn = setup(tmp_path)
    run_lesson(intake, scope, Caller(scripted(conn), store_path(repo), cfg.pipeline), cfg, out=lambda _: None)
    nobody = ScriptedAsker({})  # any live call would raise
    again = Caller(nobody, store_path(repo), cfg.pipeline)
    run_lesson(intake, scope, again, cfg, out=lambda _: None)
    totals = again.log.totals()
    assert nobody.asks == [] and totals.calls == totals.cached == 11


@runs_a_check
def test_wrong_answer_key_costs_the_question_not_the_lesson(tmp_path: Path) -> None:
    repo, intake, scope, cfg, conn = setup(tmp_path)
    lines: list[str] = []
    caller = Caller(scripted(conn, wrong_trace_key=True), store_path(repo), cfg.pipeline)
    folder = run_lesson(intake, scope, caller, cfg, out=lines.append)
    assert [q["id"] for q in payload(folder)["lesson"]["questions"]] == ["q1", "q3"]
    assert any(re.search(r"note: dropped questions\[1\] \(q2\): answer_keys", line) for line in lines)


def test_a_step_the_reviewer_rejects_fails_the_run(tmp_path: Path) -> None:
    repo, intake, scope, cfg, conn = setup(tmp_path)
    base = route(conn)

    def reject_s2(ask: Ask) -> str:
        if ask.stage == "review" and "Discounts at checkout" in ask.user:
            return review_reply(ask, "wrong")
        return base(ask)

    asker = ScriptedAsker({s: [reject_s2] for s in STAGES})
    with pytest.raises(RunFailedError, match="step s2") as failed:
        run_lesson(intake, scope, Caller(asker, store_path(repo), cfg.pipeline), cfg, out=lambda _: None)
    assert "rejected every sentence: sentence 1: wrong: checked" in str(failed.value)  # say why


def test_cli_says_a_failed_run_can_be_continued(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from explain_this import cli

    def failed(*args: object, **kwargs: object) -> Path:
        raise RunFailedError("step s1 (Costs): the reviewer rejected every sentence: sentence 1: wrong: no")

    monkeypatch.setattr(cli, "run_lesson", failed)
    repo, _, conn = py_shop(tmp_path)
    with answered_by(py_shop_route(conn)):  # the map, drawn first
        assert main(["run", "--repo", str(repo), "--yes", "--no-open", "--slug", "x"]) == 1
    err = capsys.readouterr().err
    assert "FAIL: step s1 (Costs)" in err and "run the same command again" in err.lower()


def test_budget_stop_says_how_to_continue(tmp_path: Path) -> None:
    repo, intake, scope, cfg, conn = setup(tmp_path, max_cost_usd=CALL_USD)
    with answered_by(route(conn)), pytest.raises(RunFailedError, match="cost limit"):
        run_lesson(
            intake, scope, Caller(ClaudeAsker(), store_path(repo), cfg.pipeline), cfg, out=lambda _: None
        )
    usage = json.loads((project_dir(repo) / "lessons" / "discounts" / "work" / "usage.json").read_text())
    assert usage["totals"]["calls"] == 1  # the concept map; the next call was refused


def test_cli_needs_yes_without_a_terminal(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, _, _ = py_shop(tmp_path)
    assert main(["run", "--repo", str(repo)]) == 2
    out, err = capsys.readouterr()
    assert out.startswith("Explaining commit ") and "--yes" in err


def test_cli_stops_when_there_is_nothing_to_explain(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "bin"
    repo.mkdir()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], cwd=repo, check=True)
    (repo / "logo.png").write_bytes(b"\x89PNG\x00\x01\x02")
    subprocess.run([*git, "add", "-A"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-qm", "binary only"], cwd=repo, check=True)
    assert main(["run", "--repo", str(repo), "--yes"]) == 2
    assert "nothing to explain" in capsys.readouterr().err


def test_cli_run_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, _, conn = py_shop(tmp_path)
    argv = [
        "run",
        "--repo",
        str(repo),
        "--yes",
        "--no-open",
        "--slug",
        "cli",
        "--goal",
        "understand",
        "--familiarity",
        "somewhat",
        "--minutes",
        "6",
    ]
    with answered_by(py_shop_route(conn)) as asks:
        assert main(argv) == 0
    assert f"built {project_dir(repo) / 'lessons' / 'cli' / 'index.html'}" in capsys.readouterr().out
    assert len(asks) == 13  # 2 for the map, 11 for the lesson


def test_a_prerequisite_cycle_is_cut_and_the_lesson_still_builds(tmp_path: Path) -> None:
    repo, intake, scope, cfg, conn = setup(tmp_path)
    base = route(conn)
    cmap = json.loads(base(Ask("concept_map", "medium", "", "", {})))
    back = {"concept_id": "discounted_checkout", "origin": "inferred", "confidence": 0.2}
    cmap["concepts"][0]["prerequisites"] = [back]  # discount_rule ⇄ discounted_checkout

    def cyclic(ask: Ask) -> str:
        return json.dumps(cmap) if ask.stage == "concept_map" else base(ask)

    asker = ScriptedAsker({s: [cyclic] for s in STAGES})
    folder = run_lesson(intake, scope, Caller(asker, store_path(repo), cfg.pipeline), cfg, out=lambda _: None)
    assert [s["id"] for s in payload(folder)["lesson"]["steps"]] == ["s0", "s1", "s2"]
    plan = json.loads((folder / "work" / "plan.json").read_text())
    assert plan["cut_edges"] == [["discounted_checkout", "discount_rule"]]


def test_rerun_after_a_rejected_step_asks_again_only_for_that_step(tmp_path: Path) -> None:
    repo, intake, scope, cfg, conn = setup(tmp_path)
    base = route(conn)

    def reject_s2(ask: Ask) -> str:
        if ask.stage == "review" and "Discounts at checkout" in ask.user:
            return review_reply(ask, "wrong")
        return base(ask)

    first = ScriptedAsker({s: [reject_s2] for s in STAGES})
    with pytest.raises(RunFailedError, match="step s2"):
        run_lesson(intake, scope, Caller(first, store_path(repo), cfg.pipeline), cfg, out=lambda _: None)
    again = ScriptedAsker({s: [base] for s in STAGES})
    run_lesson(intake, scope, Caller(again, store_path(repo), cfg.pipeline), cfg, out=lambda _: None)
    assert again.count("concept_map") == 0 and again.count("write_step") == 1 and again.count("novice") == 1
    assert (
        again.count("big_picture") == 1 and again.count("review") == 2
    )  # s2, and the big picture written now


def test_cli_stops_when_no_changed_line_is_readable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "latin"
    repo.mkdir()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], cwd=repo, check=True)
    (repo / "notes.txt").write_bytes("caf\xe9 cr\xe8me\n".encode("latin-1"))
    subprocess.run([*git, "add", "-A"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-qm", "latin-1"], cwd=repo, check=True)
    subprocess.run([*git, "rm", "-q", "notes.txt"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-qm", "delete it"], cwd=repo, check=True)
    assert main(["run", "--repo", str(repo), "--yes"]) == 2
    assert "nothing to explain" in capsys.readouterr().err


def test_cli_reports_an_unexpected_error_in_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _, _ = py_shop(tmp_path)

    def broken(ask: Ask) -> str:
        raise RuntimeError("database disk image is malformed\nin store.db")

    with answered_by(broken):
        assert main(["run", "--repo", str(repo), "--yes", "--no-open", "--slug", "x"]) == 1
    err = capsys.readouterr().err
    assert "FAIL: RuntimeError: database disk image is malformed" in err and "Traceback" not in err
    assert "run the same command again" in err.lower()


def test_cli_prints_why_the_final_build_was_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """E.g. a file edited during the run: say which, not just 'failed verification'."""
    from explain_this.build_lesson import BuildRefusedError
    from explain_this.pipeline import run as run_module
    from explain_this.verify import Report

    def refused(*args: object, **kwargs: object) -> Path:
        report = Report()
        report.error("staleness", "shop/pricing.py", "shop/pricing.py changed since adapt")
        raise BuildRefusedError(report)

    monkeypatch.setattr(run_module, "build", refused)
    repo, _, conn = py_shop(tmp_path)
    with answered_by(py_shop_route(conn)):
        assert main(["run", "--repo", str(repo), "--yes", "--no-open", "--slug", "x"]) == 1
    captured = capsys.readouterr()
    shown = captured.out + captured.err
    assert "staleness" in shown and "shop/pricing.py changed since adapt" in shown
    assert "finished model calls are cached" not in shown
