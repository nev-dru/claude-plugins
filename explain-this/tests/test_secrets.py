import subprocess
from pathlib import Path

import pytest

from explain_this.adapters.code import CodeAdapter
from explain_this.adapters.secrets import is_secret_like
from explain_this.store.db import open_store
from explain_this.verify.runners import snapshot_commit
from tests.repo_builder import build_repo


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        "app/.env.local",
        "certs/server.pem",
        "id_ed25519",
        "deploy/prod.tfvars",
        "config/secrets.yaml",
        "credentials.json",
        ".npmrc",
        "keys/signing.key",
        "deploy/prod.env",
        ".envrc",
        ".git-credentials",
        "gcp-credentials.json",
        "service-account-prod.json",
        ".pgpass",
        "web/.htpasswd",
        "APP/.ENV",
    ],
)
def test_secret_like(path: str) -> None:
    assert is_secret_like(path)


@pytest.mark.parametrize(
    "path",
    [
        ".env.example",
        "app/.env.sample",
        "shop/secrets_manager.py",
        "keyboard.py",
        "id_ed25519.pub",
        "explain_this/adapters/secrets.py",
        "app/credentials.go",
        "lib/secrets.ts",
    ],
)
def test_not_secret_like(path: str) -> None:
    assert not is_secret_like(path)


def _dirty_repo(tmp_path: Path) -> Path:
    repo = build_repo("py_shop", tmp_path)
    (repo / ".env.local").write_text("API_TOKEN=do-not-send\n")
    (repo / "notes.py").write_text("NOTE = 'kept'\n")
    return repo


def test_secret_like_files_are_never_indexed(tmp_path: Path) -> None:
    repo = _dirty_repo(tmp_path)
    conn = open_store(tmp_path / "s.db")
    report = CodeAdapter(repo).load(str(repo), conn)
    assert conn.execute("SELECT count(*) FROM nodes WHERE path = '.env.local'").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM nodes WHERE body LIKE '%do-not-send%'").fetchone()[0] == 0
    assert any(p == ".env.local" and "secret" in why for p, why in report.skipped)
    assert conn.execute("SELECT count(*) FROM nodes WHERE path = 'notes.py'").fetchone()[0] > 0


def test_check_snapshots_leave_secret_like_files_out(tmp_path: Path) -> None:
    repo = _dirty_repo(tmp_path)
    sha = snapshot_commit(repo)
    names = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", sha], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.split()
    assert "notes.py" in names and ".env.local" not in names


def test_code_named_like_a_secret_stays_in_snapshots(tmp_path: Path) -> None:
    repo = _dirty_repo(tmp_path)
    (repo / "shop" / "secrets.py").write_text("def lookup(name: str) -> str:\n    return name\n")
    names = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", snapshot_commit(repo)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert "shop/secrets.py" in names and ".env.local" not in names


def _deleted_env_repo(tmp_path: Path) -> Path:
    repo = build_repo("py_shop", tmp_path)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    (repo / ".env").write_text("AWS_SECRET_ACCESS_KEY=supersecretvalue123\n")
    subprocess.run([*git, "add", "-A"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-qm", "oops"], cwd=repo, check=True)
    subprocess.run([*git, "rm", "-q", ".env"], cwd=repo, check=True)
    (repo / "notes.py").write_text("NOTE = 'kept'\n")
    subprocess.run([*git, "add", "-A"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-qm", "remove the committed .env"], cwd=repo, check=True)
    return repo


def test_deleted_secret_like_file_is_never_indexed(tmp_path: Path) -> None:
    from explain_this.pipeline.intake import scope_line, scope_of

    repo = _deleted_env_repo(tmp_path)
    conn = open_store(tmp_path / "s.db")
    CodeAdapter(repo).load(str(repo), conn)
    assert conn.execute("SELECT count(*) FROM nodes WHERE body LIKE '%supersecretvalue%'").fetchone()[0] == 0
    scope = scope_of(repo, None)
    assert scope.secret_like == [".env"] and "Skipped as secret-like: .env." in scope_line(scope)
