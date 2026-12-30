"""Git access with exact path handling (-z, no quoting) and an empty-tree base for root commits."""

import hashlib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

WORKTREE = "WORKTREE"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class Hunk:
    path: str
    old_path: str
    old_start: int
    old_len: int
    new_start: int
    new_len: int


@dataclass(frozen=True)
class Commit:
    sha: str
    subject: str
    body: str
    files: list[str]

    def message(self) -> str:
        return f"{self.subject}\n\n{self.body}".strip()


@dataclass(frozen=True)
class ChangeSet:
    repo: Path
    base: str | None
    head: str
    head_sha: str
    dirty: bool
    hunks: list[Hunk]
    changed: list[str]
    deleted: list[str]


def _git(repo: Path, *args: str, check: bool = True) -> bytes:
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=off", *args], cwd=repo, capture_output=True, check=False
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout


def repo_root(path: Path) -> Path:
    return Path(_git(path, "rev-parse", "--show-toplevel").decode().strip())


def head_sha(repo: Path) -> str | None:
    out = _git(repo, "rev-parse", "--verify", "-q", "HEAD", check=False).decode().strip()
    return out or None


def is_dirty(repo: Path) -> bool:
    return bool(_git(repo, "status", "--porcelain", "-z").strip(b"\0"))


def parent(repo: Path, sha: str) -> str | None:
    out = _git(repo, "rev-parse", "--verify", "-q", f"{sha}^", check=False).decode().strip()
    return out or None


def untracked_files(repo: Path) -> list[str]:
    raw = _git(repo, "ls-files", "--others", "--exclude-standard", "-z")
    return [p for p in raw.decode().split("\0") if p]


def _name_status(repo: Path, args: list[str]) -> tuple[list[str], list[str]]:
    raw = _git(repo, "diff", "--name-status", "-z", "--no-renames", *args).decode().split("\0")
    changed: list[str] = []
    deleted: list[str] = []
    for status, path in zip(raw[0::2], raw[1::2], strict=False):
        (deleted if status == "D" else changed).append(path)
    return changed, deleted


def _file_hunks(repo: Path, args: list[str], path: str) -> list[Hunk]:
    """Hunks for one file. Paths come from the -z name-status list, never from diff headers (git C-quotes
    unusual names there, and removed lines such as SQL `-- comments` look like `--- ` headers)."""
    raw = _git(
        repo,
        "--literal-pathspecs",
        "diff",
        "--unified=0",
        "--no-color",
        "--no-ext-diff",
        "--no-renames",
        *args,
        "--",
        path,
    )
    hunks: list[Hunk] = []
    for line in raw.decode(errors="replace").splitlines():
        if m := _HUNK.match(line):
            hunks.append(
                Hunk(
                    path=path,
                    old_path=path,
                    old_start=int(m[1]),
                    old_len=int(m[2] or 1),
                    new_start=int(m[3]),
                    new_len=int(m[4] or 1),
                )
            )
    return hunks


def _hunks(repo: Path, args: list[str], paths: list[str]) -> list[Hunk]:
    return [h for path in paths for h in _file_hunks(repo, args, path)]


def _added_file_hunks(repo: Path, paths: list[str]) -> list[Hunk]:
    out: list[Hunk] = []
    for p in paths:
        data = read_file(repo, p, WORKTREE) or b""
        n = data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1)
        out.append(Hunk(path=p, old_path="", old_start=0, old_len=0, new_start=1, new_len=n))
    return out


def resolve_changes(repo: Path, rev_range: str | None = None) -> ChangeSet:
    head = head_sha(repo)
    if head is None:
        raise RuntimeError("repository has no commits")
    if rev_range is None and is_dirty(repo):
        changed, deleted = _name_status(repo, ["HEAD"])
        untracked = untracked_files(repo)
        hunks = _hunks(repo, ["HEAD"], changed + deleted) + _added_file_hunks(repo, untracked)
        return ChangeSet(repo, head, WORKTREE, head, True, hunks, changed + untracked, deleted)
    if rev_range is None:
        base, tip = parent(repo, head), head
    else:
        left, _, right = rev_range.partition("..")
        base = _git(repo, "rev-parse", left).decode().strip()
        tip = _git(repo, "rev-parse", right or "HEAD").decode().strip()
    args = [base or EMPTY_TREE, tip]
    changed, deleted = _name_status(repo, args)
    return ChangeSet(repo, base, tip, tip, False, _hunks(repo, args, changed + deleted), changed, deleted)


def span(cs: ChangeSet) -> str | None:
    """The range that resolves to this change again, whatever has moved since; None for uncommitted changes.
    The first commit has no parent, so its range starts at the empty tree."""
    return None if cs.dirty else f"{cs.base or EMPTY_TREE}..{cs.head}"


def patch(repo: Path, base: str, tip: str) -> bytes:
    """The change as a diff other programs can read, whatever the reader's own git settings make of one."""
    plain = ("--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/")
    return _git(repo, "diff", *plain, base, tip)


def read_file(repo: Path, path: str, rev: str) -> bytes | None:
    if rev == WORKTREE:
        target = repo / path
        if target.is_symlink():  # never follow links: they can point outside the repo (e.g. credentials)
            return None
        return target.read_bytes() if target.is_file() else None
    proc = subprocess.run(["git", "show", f"{rev}:{path}"], cwd=repo, capture_output=True, check=False)
    return proc.stdout if proc.returncode == 0 else None


def tracked_files(repo: Path, rev: str) -> list[str]:
    if rev == WORKTREE:
        raw = _git(repo, "ls-files", "-z")
        return [p for p in raw.decode().split("\0") if p] + untracked_files(repo)
    raw = _git(repo, "ls-tree", "-r", "--name-only", "-z", rev)
    return [p for p in raw.decode().split("\0") if p]


def rev_label(rev: str, content: bytes) -> str:
    if rev == WORKTREE:
        return "wt-" + hashlib.sha1(content, usedforsecurity=False).hexdigest()[:8]
    return rev[:12]


def file_changed_since(repo: Path, path: str, rev: str) -> bool:
    proc = subprocess.run(
        ["git", "--literal-pathspecs", "diff", "--quiet", rev, "--", path],
        cwd=repo,
        capture_output=True,
        check=False,
    )
    return proc.returncode != 0


def commit_subjects(repo: Path, rev_range: str | None, head_sha: str, limit: int = 5) -> list[str]:
    """Subjects of the commits being explained, newest first. Shown as labelled metadata, never cited."""
    target = (
        ["-n", str(limit), rev_range]
        if rev_range and ".." in rev_range
        else ["-n", "1", rev_range or head_sha]
    )
    proc = subprocess.run(
        ["git", "log", "--format=%s", *target], cwd=repo, capture_output=True, text=True, check=False
    )
    return proc.stdout.splitlines() if proc.returncode == 0 else []


def added_files(cs: ChangeSet) -> set[str]:
    """The changed paths this change creates, untracked files included."""
    args = ["HEAD"] if cs.dirty else [cs.base or EMPTY_TREE, cs.head]
    raw = _git(cs.repo, "diff", "--name-only", "--diff-filter=A", "-z", "--no-renames", *args)
    new = {p for p in raw.decode().split("\0") if p}
    return new | set(untracked_files(cs.repo)) if cs.dirty else new


_RECORD, _FIELD = "\x1e", "\x1f"


def commits(cs: ChangeSet, limit: int = 300) -> list[Commit]:
    """The commits being explained, newest first, each with its whole message and the paths it touches.
    Uncommitted changes have none. Merge commits are left out: git lists no paths for them."""
    if cs.dirty:
        return []
    span = f"{cs.base}..{cs.head}" if cs.base else cs.head  # no base: the first commit, which has no parent
    raw = _git(
        cs.repo,
        "log",
        "--no-merges",
        "--no-renames",
        "--name-only",
        f"--format={_RECORD}%H{_FIELD}%s{_FIELD}%b{_FIELD}",
        "-n",
        str(limit),
        span,
        check=False,
    ).decode(errors="replace")
    out: list[Commit] = []
    for record in raw.split(_RECORD)[1:]:
        sha, subject, body, names = record.split(_FIELD, 3)
        out.append(Commit(sha, subject, body.strip(), [n for n in names.split("\n") if n]))
    return out
