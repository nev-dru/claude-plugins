"""Stage 0, intake: what to explain, the one-line scope confirmation, remembered answers."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from explain_this import paths
from explain_this.adapters.git import ChangeSet, commit_subjects, resolve_changes, untracked_files
from explain_this.adapters.roles import files_by_role
from explain_this.adapters.secrets import is_secret_like
from explain_this.build_lesson import slugify

GOALS = ("understand", "review", "plan")
FAMILIARITY = ("new", "somewhat", "expert")
MINUTES = ("3", "6")
GOAL_TEXT = {
    "understand": "understand this change",
    "review": "review this change before merging it",
    "plan": "plan follow-up work on this code",
}
Prompter = Callable[[str, tuple[str, ...], str], str]  # (question, options, default) → answer


@dataclass(frozen=True)
class Brief:
    """What every writing stage is told about the learner and the lesson."""

    goal: str
    familiarity: str
    minutes: int
    change: str = ""

    def render(self) -> str:
        head = (
            f"# Learner\nGoal: {GOAL_TEXT[self.goal]}. Familiarity with this code: {self.familiarity}. "
            f"Lesson length: about {self.minutes} minutes.\n"
        )
        return head + self.change


@dataclass(frozen=True)
class Intake:
    repo: Path
    rev_range: str | None
    goal: str
    familiarity: str
    minutes: int
    slug: str
    change: str = ""

    def brief(self) -> Brief:
        return Brief(self.goal, self.familiarity, self.minutes, change=self.change)


@dataclass(frozen=True)
class Scope:
    description: str
    head: str
    files: list[str]
    untracked: list[str]
    secret_like: list[str]
    hunks: int
    changed_lines: int
    subjects: list[str] = field(default_factory=list[str])


UNCOMMITTED = "uncommitted changes"


def _describe(rev_range: str | None, dirty: bool, head_sha: str) -> str:
    return UNCOMMITTED if dirty else (rev_range or f"commit {head_sha[:7]}")


def _subjects(repo: Path, rev_range: str | None, cs: ChangeSet) -> list[str]:
    return [] if cs.dirty else commit_subjects(repo, rev_range, cs.head_sha)


def scope_of(repo: Path, rev_range: str | None) -> Scope:
    cs = resolve_changes(repo, rev_range)
    untracked = set(untracked_files(repo)) if cs.dirty else set[str]()
    files = [p for p in cs.changed if not is_secret_like(p)]
    hunks = [h for h in cs.hunks if not (is_secret_like(h.path) or is_secret_like(h.old_path))]
    secret = {p for p in [*cs.changed, *cs.deleted] if is_secret_like(p)}
    return Scope(
        description=_describe(rev_range, cs.dirty, cs.head_sha),
        head=cs.head_sha[:7],
        files=files,
        untracked=sorted(untracked.intersection(files)),
        secret_like=sorted(secret),
        hunks=len(hunks),
        changed_lines=sum(h.new_len + h.old_len for h in hunks),
        subjects=_subjects(repo, rev_range, cs),
    )


def change_line(s: Scope) -> str:
    """One line for the player: what is being explained."""
    return s.description + (f': "{s.subjects[0]}"' if len(s.subjects) == 1 else "")


def change_text(s: Scope, area: str = "") -> str:
    """# The change: what is being explained and what kind of files it touches. `area` names the one area of
    it a lesson is about, whose files `s` then lists."""
    lines = ["# The change", change_line(s)]
    if len(s.subjects) > 1:
        lines += ["Commits:", *(f"- {x}" for x in s.subjects)]
    if area:
        lines.append(f"This lesson is about one area of the change only: {area}.")
    lines += ["Files by kind:", files_by_role(s.files)]
    return "\n".join(lines) + "\n"


def _names(paths_: list[str]) -> str:
    shown = ", ".join(paths_[:5])
    return shown + (f" and {len(paths_) - 5} more" if len(paths_) > 5 else "")


def scope_line(s: Scope) -> str:
    parts = [
        f"Explaining {s.description}: {len(s.files)} file(s), {s.hunks} hunk(s), "
        f"{s.changed_lines} changed line(s)."
    ]
    if s.untracked:
        parts.append(f"Untracked files included: {_names(s.untracked)}.")
    if s.secret_like:
        parts.append(f"Skipped as secret-like: {_names(s.secret_like)}.")
    return " ".join(parts)


def prefs_path() -> Path:
    return paths.data_home() / "prefs.json"


def _load_prefs() -> dict[str, object]:
    try:
        data: object = json.loads(prefs_path().read_text())
    except (OSError, ValueError):
        return {}
    return {str(k): v for k, v in cast(dict[object, object], data).items()} if isinstance(data, dict) else {}


_ANSWERS = {  # name: (the choices, the default)
    "goal": (GOALS, "understand"),
    "familiarity": (FAMILIARITY, "somewhat"),
    "minutes": (MINUTES, "6"),
}


def _remembered(prefs: dict[str, object], name: str) -> str | None:
    answer = str(prefs.get(name, ""))
    return answer if answer in _ANSWERS[name][0] else None


def usual_answers() -> dict[str, str]:
    """What a lesson gets when nothing is asked: the remembered answers, else the defaults."""
    prefs = _load_prefs()
    return {name: _remembered(prefs, name) or default for name, (_, default) in _ANSWERS.items()}


def _save_prefs(i: Intake) -> None:
    p = prefs_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"goal": i.goal, "familiarity": i.familiarity, "minutes": i.minutes}))
    tmp.replace(p)


def _default_slug(scope: Scope) -> str:
    stem = Path(scope.files[0]).stem if scope.files else "change"
    prefix = "wip" if scope.description == "uncommitted changes" else scope.head
    return slugify(f"{prefix}-{stem}")


def resolve_intake(
    repo: Path,
    rev_range: str | None,
    scope: Scope,
    *,
    goal: str | None = None,
    familiarity: str | None = None,
    minutes: int | None = None,
    slug: str | None = None,
    prompter: Prompter | None = None,
) -> Intake:
    """Flags win, then remembered answers, then asking (when there is a terminal), then defaults."""
    prefs = _load_prefs()

    def pick(name: str, given: str | None, question: str) -> str:
        if given is not None:
            return given
        if (remembered := _remembered(prefs, name)) is not None:
            return remembered
        options, default = _ANSWERS[name]
        return prompter(question, options, default) if prompter else default

    intake = Intake(
        repo=repo,
        rev_range=rev_range,
        goal=pick("goal", goal, "Goal"),
        familiarity=pick("familiarity", familiarity, "How well do you know this code"),
        minutes=int(pick("minutes", None if minutes is None else str(minutes), "Minutes (3 = overview)")),
        slug=slugify(slug) if slug else _default_slug(scope),
        change=change_text(scope),
    )
    _save_prefs(intake)
    return intake
