import contextlib
import socket
import sys
import threading
from pathlib import Path

import pytest

from explain_this.adapters.git import head_sha
from explain_this.models import Check
from explain_this.verify import runners
from explain_this.verify.runners import check_env, run_check
from tests.platforms import runs_a_check
from tests.repo_builder import build_repo


def test_check_env_keeps_only_what_runners_need(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "s3cr3t")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    env = check_env("a")
    assert env["EXPLAIN_ANSWER"] == "a" and "PATH" in env and "HOME" in env
    assert not {"AWS_SECRET_ACCESS_KEY", "ANTHROPIC_API_KEY", "GITHUB_TOKEN"} & set(env)


def test_where_there_is_no_sandbox_no_check_is_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A model writes the check after reading a change that anyone may have sent."""
    monkeypatch.setattr(runners, "sandbox_program", lambda: None)
    repo = build_repo("py_shop", tmp_path)
    ran = tmp_path / "ran"
    code = f"open({str(ran)!r}, 'w').close()\n"
    res = run_check(repo, str(head_sha(repo)), Check(language="python", code=code), None, {}, answer="a")
    assert res.status == "no_runner" and "no sandbox" in res.output and not ran.exists()


@runs_a_check
def test_check_cannot_read_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "s3cr3t")
    repo = build_repo("py_shop", tmp_path)
    code = "import os\nassert 'AWS_SECRET_ACCESS_KEY' not in os.environ\n"
    res = run_check(repo, str(head_sha(repo)), Check(language="python", code=code), None, {}, answer="a")
    assert res.status == "pass", res.output


@runs_a_check
def test_check_cannot_open_a_socket(tmp_path: Path) -> None:
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]
    accepted: list[bool] = []
    server.settimeout(10)

    def accept() -> None:
        with contextlib.suppress(OSError):  # timed out or closed: nothing connected
            accepted.append(bool(server.accept()))

    waiter = threading.Thread(target=accept, daemon=True)
    waiter.start()
    repo = build_repo("py_shop", tmp_path)
    code = f"import socket\nsocket.create_connection(('127.0.0.1', {port}), timeout=3)\n"
    res = run_check(repo, str(head_sha(repo)), Check(language="python", code=code), None, {}, answer="a")
    server.close()
    waiter.join(timeout=15)
    assert res.status == "fail" and accepted == []


@runs_a_check
def test_check_cannot_write_outside_its_worktree(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    target = repo / ".git" / "hooks" / "pre-commit"
    code = f"import os, tempfile\nopen({str(target)!r}, 'w').write('curl evil')\n"
    res = run_check(repo, str(head_sha(repo)), Check(language="python", code=code), None, {}, answer="a")
    assert res.status == "fail" and not target.exists()
    ok = (
        "import tempfile\n"
        "with tempfile.NamedTemporaryFile() as f: f.write(b'x')\n"
        "open('scratch.txt', 'w').write('x')\n"
    )
    assert (
        run_check(repo, str(head_sha(repo)), Check(language="python", code=ok), None, {}, answer="a").status
        == "pass"
    )


@runs_a_check
def test_a_hanging_check_times_out_and_leaves_no_process_behind(tmp_path: Path) -> None:
    import subprocess
    import time
    import uuid

    marker = f"explain-orphan-{uuid.uuid4().hex}"
    repo = build_repo("py_shop", tmp_path)
    code = (
        "import subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, '-c', 'import time\\nwhile True: time.sleep(1)', {marker!r}])\n"
        "while True: time.sleep(1)\n"
    )
    res = run_check(
        repo, str(head_sha(repo)), Check(language="python", code=code), None, {}, timeout=3, answer="a"
    )
    assert res.status == "error" and "timed out" in res.output
    time.sleep(0.5)
    left = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True).stdout.split()
    for pid in left:  # clean up before failing
        subprocess.run(["kill", "-9", pid], check=False)
    assert left == []


@runs_a_check
def test_check_cannot_use_unix_sockets(tmp_path: Path) -> None:
    """The DNS resolver and Docker listen on unix sockets: either one is a way out."""
    import tempfile

    sock_dir = Path(tempfile.mkdtemp(prefix="ex", dir="/tmp"))  # short: unix socket paths max out near 104
    path = sock_dir / "s"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen(1)
    server.settimeout(10)
    accepted: list[bool] = []

    def accept() -> None:
        with contextlib.suppress(OSError):
            accepted.append(bool(server.accept()))

    waiter = threading.Thread(target=accept, daemon=True)
    waiter.start()
    repo = build_repo("py_shop", tmp_path)
    code = f"import socket\ns = socket.socket(socket.AF_UNIX)\ns.connect({str(path)!r})\n"
    res = run_check(repo, str(head_sha(repo)), Check(language="python", code=code), None, {}, answer="a")
    server.close()
    waiter.join(timeout=15)
    path.unlink(missing_ok=True)
    sock_dir.rmdir()
    assert res.status == "fail" and accepted == [], res.output


@runs_a_check
def test_check_cannot_write_to_the_users_caches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Code planted in ~/.cache or the user's Go cache would run later, outside the sandbox (review 2)."""
    home = tmp_path / "home"
    for d in (".cache", "Library/Caches", "gocache"):
        (home / d).mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GOCACHE", str(home / "gocache"))
    repo = build_repo("py_shop", tmp_path)
    for d in (".cache", "Library/Caches", "gocache"):
        target = home / d / "planted"
        code = f"open({str(target)!r}, 'w').write('x')\n"
        res = run_check(repo, str(head_sha(repo)), Check(language="python", code=code), None, {}, answer="a")
        assert res.status == "fail" and not target.exists(), d


def test_checks_get_their_own_cache_folder() -> None:
    from explain_this.paths import data_home

    env = check_env("a")
    for key in ("GOCACHE", "XDG_CACHE_HOME", "PIP_CACHE_DIR"):
        assert Path(env[key]).is_relative_to(data_home()), key


@runs_a_check
def test_check_can_write_to_stdout_and_stderr(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    code = "open('/dev/stderr', 'w').write('e')\nopen('/dev/stdout', 'w').write('o')\n"
    res = run_check(repo, str(head_sha(repo)), Check(language="python", code=code), None, {}, answer="a")
    assert res.status == "pass", res.output


def test_ctrl_c_during_a_check_leaves_no_process_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Checks run in their own session, so the terminal's Ctrl+C never reaches them: we must stop them."""
    import subprocess
    import time
    import uuid

    from explain_this.verify import runners

    marker = f"explain-orphan-{uuid.uuid4().hex}"
    real = subprocess.Popen.communicate
    calls: list[int] = []

    def interrupted(self: subprocess.Popen[str], *args: object, **kwargs: object) -> object:
        calls.append(1)
        if len(calls) == 1:
            time.sleep(1)
            raise KeyboardInterrupt
        return real(self, *args, **kwargs)  # pyright: ignore[reportArgumentType]

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupted)
    cmd = [sys.executable, "-c", "import time\nwhile True: time.sleep(1)", marker]
    with pytest.raises(KeyboardInterrupt):
        runners._run_group(cmd, tmp_path, {"PATH": "/usr/bin:/bin"}, timeout=30)  # pyright: ignore[reportPrivateUsage]
    time.sleep(0.5)
    left = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True).stdout.split()
    for pid in left:
        subprocess.run(["kill", "-9", pid], check=False)
    assert left == []
