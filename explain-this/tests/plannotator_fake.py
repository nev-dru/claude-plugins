"""A stand-in for the `plannotator` program, for tests that press Comment in Plannotator. It works out the
diff it would show from its arguments as Plannotator 0.29.46 does, prints what that version prints, and ends
when the test says how. The real one opens a browser and keeps a history of reviews in the home folder."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

LINK = "http://localhost:51348"
DISMISSED = {"decision": "dismissed", "message": "Review session closed without feedback."}


class Plannotator:
    """The reader's side of the stand-in: what a review shows, and how it ends."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._folder = tmp_path / "plannotator"
        self._folder.mkdir()
        program = self._folder / "plannotator"
        program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{__file__}" "{self._folder}" "$@"\n')
        program.chmod(0o755)
        monkeypatch.setenv("PATH", f"{self._folder}{os.pathsep}{os.environ['PATH']}")

    def refuse(self, *lines: str) -> None:
        """The next reviews print these lines and open nothing."""
        (self._folder / "refusal").write_text("\n".join(lines) + "\n")

    def shows(self) -> list[str]:
        """The files in the diff of the review now open."""
        shown = self._folder / "shown.diff"
        _until(shown.exists)
        return sorted(
            line.split(" b/", 1)[1].strip()
            for line in shown.read_text().splitlines()
            if line.startswith("diff --git ")
        )

    def end(self, outcome: dict[str, str]) -> None:
        """End the review as if the reader had pressed the button for `outcome`."""
        _until((self._folder / "shown.diff").exists)
        part = self._folder / "part"
        part.write_text(json.dumps(outcome))
        part.rename(self._folder / "outcome")

    def send(self, comments: str) -> None:
        self.end({"decision": "annotated", "message": comments})

    def wait_until_ended(self) -> None:
        """Until the last review's process is gone, although nobody ended it here."""
        process = int((self._folder / "process").read_text())
        _until(lambda: not _runs(process))


def _until(ready: object, seconds: float = 20) -> None:
    assert callable(ready)
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end, "nothing happened in time"
        time.sleep(0.02)


def _runs(process: int) -> bool:
    try:
        os.kill(process, 0)
    except ProcessLookupError:
        return False
    return True


def _git_diff(repo: str, *args: str, ok: tuple[int, ...] = (0,)) -> str:
    done = subprocess.run(["git", "diff", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert done.returncode in ok, done.stderr
    return done.stdout


def _diff(args: list[str]) -> str:
    """What `plannotator review` shows for the arguments after `--json --title TEXT`."""
    match args:
        case ["--git", "--diff-type", "uncommitted", repo]:  # HEAD to the files as they are, new ones too
            listed = ["git", "ls-files", "--others", "--exclude-standard"]
            new = subprocess.check_output(listed, cwd=repo, text=True).splitlines()
            added = [_git_diff(repo, "--no-index", "/dev/null", path, ok=(1,)) for path in new]
            return _git_diff(repo, "HEAD") + "".join(added)
        case ["--git", "--diff-type", "branch", "--base", base, repo]:
            names_a_commit = ["git", "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"]
            if subprocess.run(names_a_commit, cwd=repo, stdout=subprocess.DEVNULL, check=False).returncode:
                raise SystemExit(f"Base ref not found: {base}")
            return _git_diff(repo, f"{base}..HEAD")
        case ["--patch-file", "-"]:
            return sys.stdin.read()
        case _:
            raise SystemExit(f"Unknown arguments: {args}")


def _review(folder: Path, args: list[str]) -> None:
    refusal = folder / "refusal"
    if refusal.exists():
        print(refusal.read_text(), end="", file=sys.stderr)
        raise SystemExit(1)
    assert args[:3] == ["review", "--json", "--title"]
    (folder / "process").write_text(str(os.getpid()))
    part = folder / "diff.part"
    part.write_text(_diff(args[4:]))
    print(f"\n  Plannotator session ready: {LINK}", file=sys.stderr, flush=True)
    part.rename(folder / "shown.diff")
    outcome = folder / "outcome"
    _until(outcome.exists, 60)
    print(outcome.read_text(), flush=True)
    outcome.unlink()
    (folder / "shown.diff").unlink()


if __name__ == "__main__":
    _review(Path(sys.argv[1]), sys.argv[2:])
