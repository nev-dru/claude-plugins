import json
from pathlib import Path

from explain_this.pipeline.intake import (
    Intake,
    change_text,
    prefs_path,
    resolve_intake,
    scope_line,
    scope_of,
)
from tests.repo_builder import build_repo


def test_scope_of_last_commit(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    scope = scope_of(repo, None)
    assert scope.description.startswith("commit ") and "shop/pricing.py" in scope.files
    assert scope.hunks > 0 and scope.changed_lines > 0 and scope.untracked == [] and scope.secret_like == []


def test_scope_line_lists_untracked_and_secret_like(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    (repo / ".env.local").write_text("API_TOKEN=x\n")
    (repo / "notes.py").write_text("NOTE = 1\n")
    scope = scope_of(repo, None)
    line = scope_line(scope)
    assert scope.description == "uncommitted changes"
    assert "Untracked files included: notes.py." in line and "Skipped as secret-like: .env.local." in line
    assert ".env.local" not in scope.files


def test_flags_win_then_prefs_then_asking_then_defaults(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    scope = scope_of(repo, None)
    asked: list[str] = []

    def prompter(question: str, options: tuple[str, ...], default: str) -> str:
        asked.append(question)
        return options[-1]

    first = resolve_intake(repo, None, scope, goal="review", prompter=prompter)
    assert first.goal == "review" and first.familiarity == "expert" and first.minutes == 6
    assert len(asked) == 2  # familiarity and minutes; goal came from the flag
    assert json.loads(prefs_path().read_text()) == {"goal": "review", "familiarity": "expert", "minutes": 6}
    asked.clear()
    second = resolve_intake(repo, None, scope, minutes=3, prompter=prompter)
    assert (second.goal, second.familiarity, second.minutes) == ("review", "expert", 3) and asked == []


def test_no_prompter_uses_defaults_and_a_slug_from_the_change(tmp_path: Path) -> None:
    repo = build_repo("py_shop", tmp_path)
    scope = scope_of(repo, None)
    intake = resolve_intake(repo, None, scope)
    assert intake == Intake(repo, None, "understand", "somewhat", 6, intake.slug, change=change_text(scope))
    assert intake.slug.startswith(scope.head + "-") and intake.slug == intake.slug.lower()
    assert "Familiarity with this code: somewhat" in intake.brief().render()


def test_scope_names_the_commit_and_the_kinds_of_file(tmp_path: Path) -> None:
    from explain_this.pipeline.intake import change_line, change_text, scope_of
    from tests.pipeline_fakes import py_shop

    repo, _, _ = py_shop(tmp_path)
    scope = scope_of(repo, None)
    assert len(scope.subjects) == 1
    text = change_text(scope)
    assert text.startswith(
        f'# The change\ncommit {scope.head}: "{scope.subjects[0]}"\nFiles by kind:\n- code: '
    )
    assert change_line(scope) == f'commit {scope.head}: "{scope.subjects[0]}"'
