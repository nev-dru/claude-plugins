"""Run answer-key checks in a throwaway git worktree.

Checks run in a sandbox with a minimal environment and no network. Where there is no sandbox, none is run."""

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from explain_this.adapters.git import WORKTREE
from explain_this.adapters.secrets import is_secret_like
from explain_this.models import Check
from explain_this.paths import data_home

_EXT = {"python": "py", "go": "go", "typescript": "ts", "javascript": "js", "ruby": "rb", "rust": "rs"}
_MARKERS = {
    "package.json": "npm test",
    "Cargo.toml": "cargo test",
    "pom.xml": "mvn test",
    "build.gradle": "gradle test",
    "Makefile": "make test",
}


@dataclass(frozen=True)
class RunResult:
    status: Literal["pass", "fail", "error", "no_runner"]
    runner: str | None
    output: str


_ENV_KEEP = (
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TMPDIR",
    "TERM",
    "SHELL",
    "GOPATH",
    "GOCACHE",
    "GOMODCACHE",
    "GOFLAGS",
    "GOROOT",
    "VIRTUAL_ENV",
    "CARGO_HOME",
    "RUSTUP_HOME",
    "JAVA_HOME",
    "NODE_PATH",
)
# No network, unix sockets included (the DNS resolver and Docker listen on them), and writes only to the
# check's own scratch folder and the checks' private cache, so a check can't plant code that runs later
# outside the sandbox. The user's own caches (~/.cache, GOCACHE, the Go module cache) are read-only.
SANDBOX_PROFILE = (
    "(version 1)(allow default)(deny network*)(deny file-write*)"
    '(allow file-write* (literal "/dev/null") (literal "/dev/tty") (literal "/dev/stdout")'
    ' (literal "/dev/stderr") (subpath "/dev/fd") {writable})'
)
_CACHE_ENV = {
    "GOCACHE": "go-build",
    "XDG_CACHE_HOME": "xdg",
    "PIP_CACHE_DIR": "pip",
    "npm_config_cache": "npm",
}


def check_cache() -> Path:
    """Shared by checks only: nothing outside the sandbox reads it."""
    return data_home() / "check-cache"


def _quoted(p: Path) -> str:
    return '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'


def sandbox_profile(writable: list[Path]) -> str:
    """Paths are resolved: the sandbox sees /private/var/..., not the /var/... symlink."""
    return SANDBOX_PROFILE.format(writable=" ".join(f"(subpath {_quoted(p.resolve())})" for p in writable))


def check_env(answer: str) -> dict[str, str]:
    """No credentials (AWS, model keys, tokens) reach model-written code."""
    env = {k: v for k in _ENV_KEEP if (v := os.environ.get(k)) is not None}
    env.update({"EXPLAIN_ANSWER": answer, "GOPROXY": "off", "GOTOOLCHAIN": "local"})
    env.update({k: str(check_cache() / d) for k, d in _CACHE_ENV.items()})
    return env


def sandbox_program() -> str | None:
    return shutil.which("sandbox-exec") if sys.platform == "darwin" else None


def _sandboxed(program: str, cmd: list[str], scratch: Path) -> list[str]:
    cache = check_cache()
    cache.mkdir(parents=True, exist_ok=True)
    return [program, "-p", sandbox_profile([scratch, cache]), *cmd]


def detect_runner(repo: Path, language: str, overrides: dict[str, str]) -> str | None:
    if language in overrides:
        return f"custom:{overrides[language]}"
    if language == "python":
        return "python"
    if language == "go" and (repo / "go.mod").exists():
        return "go"
    return None


def project_test_commands(repo: Path) -> list[str]:
    return [cmd for marker, cmd in _MARKERS.items() if (repo / marker).exists()]


_SNAPSHOT_IDENTITY = {  # the snapshot is a throwaway object; it must not depend on the user's git identity
    "GIT_AUTHOR_NAME": "explain-this",
    "GIT_AUTHOR_EMAIL": "explain-this@localhost",
    "GIT_COMMITTER_NAME": "explain-this",
    "GIT_COMMITTER_EMAIL": "explain-this@localhost",
}


def repo_python(repo: Path, overrides: dict[str, str]) -> str:
    """The target repo's interpreter."""
    if "python_interpreter" in overrides:
        return overrides["python_interpreter"]
    for venv in (".venv", "venv", "env"):
        candidate = repo / venv / "bin" / "python"
        if candidate.exists():
            return str(candidate)
    return "python3"


class WorktreeError(RuntimeError):
    pass


def _git(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, env=env, check=False)
    if proc.returncode != 0:
        raise WorktreeError(f"git {args[0]} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def snapshot_commit(repo: Path) -> str:
    """A commit of the current working tree, untracked files included, without touching the real index."""
    with tempfile.TemporaryDirectory(prefix="explain-index-") as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index"), **_SNAPSHOT_IDENTITY}
        _git(repo, "read-tree", "HEAD", env=env)
        # Secret-like files never enter the snapshot, and are never hashed into the repo's objects.
        listed = _git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", env=env)
        secret = [f for f in listed.split("\0") if f and is_secret_like(f)]
        if secret:
            _git(repo, "rm", "--cached", "-q", "--ignore-unmatch", "--", *secret, env=env)
        _git(repo, "add", "-A", "--", ".", *(f":(exclude,literal){f}" for f in secret), env=env)
        tree = _git(repo, "write-tree", env=env)
        return _git(repo, "commit-tree", tree, "-p", "HEAD", "-m", "explain-this check snapshot", env=env)


@contextmanager
def _worktree(repo: Path, rev: str) -> Generator[Path]:
    target = snapshot_commit(repo) if rev == WORKTREE else rev
    with tempfile.TemporaryDirectory(prefix="explain-check-") as tmp:
        wt = Path(tmp) / "wt"
        _git(repo, "worktree", "add", "--detach", "-q", str(wt), target)
        try:
            yield wt
        finally:
            subprocess.run(
                ["git", "worktree", "remove", "--force", str(wt)], cwd=repo, capture_output=True, check=False
            )


def _command(
    runner: str, wt: Path, check: Check, cited_path: str | None, python: str = "python3", answer: str = ""
) -> tuple[list[str], dict[str, str]]:
    env = check_env(answer)
    if runner == "python":
        (wt / "_explain_check.py").write_text(check.code, encoding="utf-8")
        env["PYTHONPATH"] = str(wt)
        return [python, "_explain_check.py"], env
    if runner == "go":
        pkg_dir = Path(cited_path).parent if cited_path else Path(".")
        (wt / pkg_dir / "zz_explain_check_test.go").write_text(check.code, encoding="utf-8")
        return ["go", "test", "-v", "-count=1", "-run", "^TestExplainCheck$", f"./{pkg_dir.as_posix()}"], env
    template = runner.removeprefix("custom:")
    name = f"_explain_check.{_EXT.get(check.language, 'txt')}"
    (wt / name).write_text(check.code, encoding="utf-8")
    return ["sh", "-c", template.replace("{file}", name)], env


def _status(runner: str, returncode: int, output: str) -> Literal["pass", "fail", "error"]:
    if returncode != 0:
        return "fail"
    if runner == "go" and "--- PASS: TestExplainCheck" not in output:
        return "error"  # `go test -run` exits 0 when no test matched: that proves nothing
    return "pass"


def _run_group(cmd: list[str], cwd: Path, env: dict[str, str], timeout: int) -> tuple[int, str]:
    """Run in its own process group, so a timeout also stops anything the check started."""
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(timeout=timeout)
    except BaseException:  # a timeout, or Ctrl+C: the check's own session never receives the terminal's
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(
            subprocess.TimeoutExpired
        ):  # a process that left the group may hold the pipe
            proc.communicate(timeout=5)
        raise
    return proc.returncode, out


def run_check(
    repo: Path,
    rev: str,
    check: Check,
    cited_path: str | None,
    overrides: dict[str, str],
    timeout: int = 60,
    answer: str = "",
) -> RunResult:
    """Run `check` with the answer under test in $EXPLAIN_ANSWER."""
    sandbox = sandbox_program()
    if sandbox is None:  # a model wrote the check after reading a change that anyone may have sent
        return RunResult("no_runner", None, "no sandbox here to run a check in (sandbox-exec is macOS only)")
    runner = detect_runner(repo, check.language, overrides)
    if runner is None:
        hint = ", ".join(project_test_commands(repo)) or "none found"
        return RunResult("no_runner", None, f"no runner for {check.language}; project test commands: {hint}")
    try:
        with _worktree(repo, rev) as wt:
            cmd, env = _command(runner, wt, check, cited_path, repo_python(repo, overrides), answer)
            scratch = wt.parent  # the check's own temporary folder: its worktree and its TMPDIR
            (scratch / "tmp").mkdir(exist_ok=True)
            env["TMPDIR"] = str(scratch / "tmp")
            returncode, output = _run_group(_sandboxed(sandbox, cmd, scratch), wt, env, timeout)
    except WorktreeError as exc:
        return RunResult("error", runner, f"could not prepare worktree at {rev}: {exc}")
    except subprocess.TimeoutExpired:
        return RunResult("error", runner, f"timed out after {timeout}s")
    except OSError as exc:
        return RunResult("error", runner, f"could not start runner: {exc}")
    output = output[-4000:]
    return RunResult(_status(runner, returncode, output), runner, output)
