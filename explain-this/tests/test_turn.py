"""One command at a time in a repository. Intent: "While a lesson or map is being made for a
repository, another explain-this command in that repository waits or says it is busy, so the first
one finishes with the code it started on." The other command is a real process in each test about waiting."""

import io
import os
import signal
import sqlite3
import subprocess
import sys
from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

from explain_this.adapters.git import EMPTY_TREE
from explain_this.cli import main
from explain_this.llm import Ask
from explain_this.paths import project_dir, store_path
from explain_this.store.db import get_meta, open_store
from explain_this.turn import take_turn
from tests.cdp import ROOT
from tests.map_fakes import py_shop_route
from tests.model_fakes import answered_by
from tests.pipeline_fakes import py_shop
from tests.repo_builder import build_repo

OTHER_CHANGE = f"{EMPTY_TREE}..HEAD~1"
WAITING = "Waiting for another command in this repository to finish: "


def start(repo: Path, *args: str) -> subprocess.Popen[str]:
    """An explain-this command in a process of its own, as typed in another terminal."""
    command = [sys.executable, str(ROOT / "explain.py"), *args]
    pipe = subprocess.PIPE
    return subprocess.Popen(command, cwd=repo, stdin=subprocess.DEVNULL, stdout=pipe, stderr=pipe, text=True)


def first_words(process: subprocess.Popen[str]) -> str:
    """The first line it says about itself: that it waits, once it does."""
    assert process.stderr is not None
    return process.stderr.readline()


@contextmanager
def used_by(repo: Path, user: str) -> Generator[subprocess.Popen[str]]:
    """Another process has the repository's index until the block ends."""
    code = (
        "import sys; from pathlib import Path; from explain_this.turn import take_turn; "
        "turn = take_turn(Path(sys.argv[1]), sys.argv[2]); print('has it', flush=True); sys.stdin.read()"
    )
    command = [sys.executable, "-c", code, str(repo), user]
    with subprocess.Popen(
        command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as process:
        assert process.stdout is not None and process.stdout.readline() == "has it\n"
        try:
            yield process
        finally:
            process.kill()


def indexed(repo: Path) -> str | None:
    with closing(open_store(store_path(repo))) as conn:
        return get_meta(conn, "indexed_commit")


def commit(repo: Path, rev: str) -> str:
    return subprocess.check_output(["git", "rev-parse", rev], cwd=repo, text=True).strip()


def run_beside(repo: Path, conn: sqlite3.Connection, stage: str) -> tuple[int, str, subprocess.Popen[str]]:
    """`explain-this run` on the last commit. When it asks the model for `stage`, `adapt` starts on another
    change, and the model answers once that command has said something. Returns the run's exit code, what
    `adapt` said and its process."""
    answer = py_shop_route(conn)
    beside: list[tuple[str, subprocess.Popen[str]]] = []

    def reply(ask: Ask) -> str:
        if ask.stage == stage and not beside:
            other = start(repo, "adapt", OTHER_CHANGE)
            beside.append((first_words(other), other))
        return answer(ask)

    choices = ["--goal", "understand", "--familiarity", "somewhat", "--minutes", "6"]
    with answered_by(reply):
        code = main(["run", "--repo", str(repo), "--yes", "--no-open", "--slug", "lesson", *choices])
    [(said, other)] = beside
    return code, said, other


@contextmanager
def at_its_question(repo: Path, minutes: float) -> Generator[tuple[subprocess.Popen[str], int]]:
    """`explain-this map` on a terminal of its own, asking whether to go on, and where to type the answer. It
    gives its user `minutes`."""
    code = (
        "import sys; from explain_this import cli, turn; "
        "turn.ANSWER_MINUTES = float(sys.argv[1]); sys.exit(cli.main(sys.argv[2:]))"
    )
    command = [sys.executable, "-c", code, str(minutes), "map", "--repo", str(repo)]
    keyboard, terminal = os.openpty()
    pipe = subprocess.PIPE
    asking = subprocess.Popen(command, cwd=ROOT, stdin=terminal, stdout=pipe, stderr=pipe, text=True)
    os.close(terminal)
    try:
        assert asking.stdout is not None
        said = ""
        while not said.endswith("Continue? [Y/n] "):
            letter = asking.stdout.read(1)
            assert letter, said
            said += letter
        yield asking, keyboard
    finally:
        asking.kill()
        os.close(keyboard)
        asking.communicate(timeout=30)


def test_a_command_left_at_its_question_ends_and_lets_the_next_one_go(tmp_path: Path) -> None:
    """A reported flaw: "a command left at its question holds up the next one, with no time limit"."""
    repo, _, _ = py_shop(tmp_path)
    with at_its_question(repo, minutes=0.02) as (forgotten, _):
        next_one = start(repo, "adapt", OTHER_CHANGE)
        try:
            next_one.communicate(timeout=30)
        finally:
            next_one.kill()
        _, err = forgotten.communicate(timeout=30)
    assert next_one.returncode == 0 and indexed(repo) == commit(repo, "HEAD~1")
    assert forgotten.returncode == 1
    assert "No answer in 0.02 minutes, so this command ended and holds nobody up. Nothing was made." in err


@pytest.mark.parametrize(("typed", "says"), [("n", ""), ("", "FAIL: ")], ids=["no", "Enter, for yes"])
def test_an_answer_in_time_is_taken(tmp_path: Path, typed: str, says: str) -> None:
    """After a yes the map is asked for, which fails here: no model answers a process that a test starts."""
    repo, _, _ = py_shop(tmp_path)
    with at_its_question(repo, minutes=1) as (asking, keyboard):
        os.write(keyboard, f"{typed}\n".encode())
        _, err = asking.communicate(timeout=30)
    assert asking.returncode == 1 and err.startswith(says) and bool(err) is bool(says)


@pytest.mark.parametrize("stage", ["map_area", "concept_map", "questions"])
def test_a_lesson_finishes_on_the_code_it_started_on_and_the_other_command_goes_next(
    tmp_path: Path, stage: str
) -> None:
    repo, _, conn = py_shop(tmp_path)
    code, said, other = run_beside(repo, conn, stage)
    assert said.startswith(f"{WAITING}explain-this run (process ")
    assert code == 0 and (project_dir(repo) / "lessons" / "lesson" / "index.html").is_file()
    out, _ = other.communicate(timeout=30)
    assert other.returncode == 0 and commit(repo, "HEAD~1") in out
    assert indexed(repo) == commit(repo, "HEAD~1")


COMMANDS = {
    "adapt": ["adapt", OTHER_CHANGE],
    "blast": ["blast", OTHER_CHANGE],
    "map": ["map", OTHER_CHANGE, "--yes"],
    "run": ["run", OTHER_CHANGE, "--yes"],
    "run --area": ["run", "--area", "a1", "--yes"],
    "verify": ["verify", "lesson.json"],
    "build": ["build", "lesson.json"],
}


@pytest.mark.parametrize("args", COMMANDS.values(), ids=COMMANDS.keys())
def test_every_command_that_uses_the_index_waits_for_it_and_ctrl_c_stops_the_wait(
    tmp_path: Path, args: list[str]
) -> None:
    repo, _, _ = py_shop(tmp_path)
    with used_by(repo, "explain-this map"):
        waiting = start(repo, *args)
        assert first_words(waiting).startswith(f"{WAITING}explain-this map (process ")
        waiting.send_signal(signal.SIGINT)
        out, err = waiting.communicate(timeout=30)
    assert (waiting.returncode, out, err) == (130, "", "stopped waiting. Nothing was made.\n")
    assert indexed(repo) == commit(repo, "HEAD")


def test_a_command_that_was_killed_does_not_leave_the_repository_locked(tmp_path: Path) -> None:
    repo, _, _ = py_shop(tmp_path)
    with used_by(repo, "explain-this run") as killed:
        waiting = start(repo, "adapt", OTHER_CHANGE)
        assert first_words(waiting).startswith(WAITING)
        killed.kill()
        waiting.communicate(timeout=30)
    assert waiting.returncode == 0 and indexed(repo) == commit(repo, "HEAD~1")


def test_another_repository_is_not_held_up(tmp_path: Path) -> None:
    busy, free = build_repo("py_shop", tmp_path / "a"), build_repo("py_shop", tmp_path / "b")
    with take_turn(busy, "explain-this run"):
        other = start(free, "adapt")
        assert first_words(other) == ""
        other.communicate(timeout=30)
    assert other.returncode == 0


def test_reasons_are_read_before_the_turn_since_the_command_piped_in_may_need_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`explain-this blast | explain-this map --reasons -` would otherwise wait for itself."""
    repo = build_repo("py_shop", tmp_path)

    class Piped(io.StringIO):
        def read(self, size: int | None = -1, /) -> str:
            take_turn(repo, "explain-this blast").close()
            return super().read(size)

    monkeypatch.setattr(sys, "stdin", Piped("Sales asked for it."))
    assert main(["map", "--repo", str(repo), "--reasons", "-"]) == 2
    out, err = capsys.readouterr()
    assert "Change map: up to" in out and "--yes" in err


def test_blast_left_open_in_a_pager_holds_nobody_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = build_repo("py_shop", tmp_path)

    class Pager(io.StringIO):
        def write(self, s: str, /) -> int:
            take_turn(repo, "explain-this run").close()
            return super().write(s)

    pager = Pager()
    monkeypatch.setattr(sys, "stdout", pager)
    assert main(["blast", "--repo", str(repo)]) == 0
    assert "What this cannot see" in pager.getvalue()
