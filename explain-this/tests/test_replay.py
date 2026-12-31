"""The full pipeline replayed offline on recorded live answers. A change to
what a stage sends makes its recording stale: these tests then fail, and the error names `make record`."""

from pathlib import Path

from explain_this.config import Config
from explain_this.llm import Caller, ReplayAsker
from explain_this.paths import store_path
from explain_this.pipeline.intake import Intake, scope_of
from explain_this.pipeline.run import run_lesson
from tests.record import RECORDED
from tests.repo_builder import build_repo
from tests.test_build import payload


def replay(tmp_path: Path) -> Path:
    repo = build_repo("py_shop", tmp_path)
    cfg = Config()
    caller = Caller(ReplayAsker(RECORDED), store_path(repo), cfg.pipeline, use_cache=False)
    return run_lesson(
        Intake(repo, None, "understand", "somewhat", 6, "py-shop"),
        scope_of(repo, None),
        caller,
        cfg,
        out=lambda _: None,
    )


def test_pipeline_replays_offline_and_verifies(tmp_path: Path) -> None:
    folder = replay(tmp_path)
    data = payload(folder)
    assert data["lesson"]["steps"] and data["lesson"]["questions"]
    assert (folder / "work" / "verify.json").read_text().count('"passed": true') == 1


def test_replay_is_deterministic(tmp_path: Path) -> None:
    first = (replay(tmp_path / "a") / "work" / "lesson.json").read_text()
    second = (replay(tmp_path / "b") / "work" / "lesson.json").read_text()
    assert first == second
