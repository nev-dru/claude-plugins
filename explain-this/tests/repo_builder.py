"""Build deterministic git repos from tests/fixtures/repos/<name>/c1, c2 trees. A commit's message is
`commit N`, or the text of <name>/cN.message when the fixture has one."""

import os
import shutil
import subprocess
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures" / "repos"
_ENV = {
    "GIT_AUTHOR_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.com",
    "GIT_COMMITTER_NAME": "Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}


def git(repo: Path, *args: str, date: str = "2026-01-01T00:00:00Z") -> str:
    """What git printed. It commits as the fixture's author, on a computer whose git knows no name too."""
    env = {**os.environ, **_ENV, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    done = subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def _overlay(src: Path, dest: Path) -> None:
    for path in src.rglob("*"):
        rel = path.relative_to(src)
        if path.is_dir() or rel.name == ".deleted":
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    deleted = src / ".deleted"
    if deleted.exists():
        for line in deleted.read_text().splitlines():
            if line.strip():
                (dest / line.strip()).unlink()


def build_repo(name: str, dest: Path, commits: int = 2) -> Path:
    repo = dest / name
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    for n in range(1, commits + 1):
        _overlay(FIXTURES / name / f"c{n}", repo)
        git(repo, "add", "-A")
        written = FIXTURES / name / f"c{n}.message"
        message = written.read_text() if written.exists() else f"commit {n}"
        git(repo, "commit", "-q", "-m", message, date=f"2026-01-0{n}T00:00:00Z")
    return repo
