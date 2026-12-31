from pathlib import Path

from explain_this.adapters.git import (
    WORKTREE,
    file_changed_since,
    head_sha,
    is_dirty,
    read_file,
    resolve_changes,
    rev_label,
    tracked_files,
)
from tests.repo_builder import build_repo


def test_default_range_is_last_commit(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    cs = resolve_changes(repo)
    assert cs.head != WORKTREE and cs.base is not None and not cs.dirty
    assert "shop/pricing.py" in cs.changed and "shop/checkout.py" in cs.changed
    assert cs.deleted == ["old_notes.py"]
    checkout = [h for h in cs.hunks if h.path == "shop/checkout.py"]
    assert checkout and all(h.new_len >= 0 for h in checkout)


def test_root_commit_diffs_against_empty_tree(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path, commits=1)
    cs = resolve_changes(repo)
    assert cs.base is None
    assert "shop/models.py" in cs.changed


def test_path_with_space_round_trips(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    cs = resolve_changes(repo)
    assert "docs/release notes.md" in cs.changed
    assert any(h.path == "docs/release notes.md" for h in cs.hunks)
    assert read_file(repo, "docs/release notes.md", cs.head) == b"Discounts up to 50% are supported.\n"


def test_deleted_file_has_old_side_hunk(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    cs = resolve_changes(repo)
    gone = [h for h in cs.hunks if h.old_path == "old_notes.py"]
    assert gone and gone[0].new_len == 0 and gone[0].old_len == 1


def test_uncommitted_changes_are_the_default_when_dirty(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    (repo / "shop" / "models.py").write_text("X = 1\n", encoding="utf-8")
    (repo / "new_file.py").write_text("Y = 2\n", encoding="utf-8")
    assert is_dirty(repo)
    cs = resolve_changes(repo)
    assert cs.head == WORKTREE and cs.dirty and cs.base == head_sha(repo)
    assert {"shop/models.py", "new_file.py"} <= set(cs.changed)
    assert read_file(repo, "new_file.py", WORKTREE) == b"Y = 2\n"


def test_explicit_range_and_tracked_files(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    cs = resolve_changes(repo, "HEAD~1..HEAD")
    assert cs.base is not None and "shop/pricing.py" in tracked_files(repo, cs.head)


def test_rev_label_and_file_changed_since(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    sha = head_sha(repo)
    assert sha is not None
    assert rev_label(sha, b"") == sha[:12]
    assert rev_label(WORKTREE, b"abc").startswith("wt-")
    assert not file_changed_since(repo, "shop/pricing.py", sha)
    (repo / "shop" / "pricing.py").write_text("changed\n", encoding="utf-8")
    assert file_changed_since(repo, "shop/pricing.py", sha)
