"""Build a lesson folder: refuses to publish until every check passes."""

import json
import re
import shutil
import sqlite3
import subprocess
import uuid
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from explain_this.adapters.git import WORKTREE, read_file, rev_label
from explain_this.adapters.roles import file_role
from explain_this.models import ConceptMap, Lesson
from explain_this.paths import project_dir, project_id
from explain_this.render import View, build_views
from explain_this.store.db import get_meta, open_learner
from explain_this.verify import Report, VerifyContext, verify

PLAYER_DIR = Path(__file__).resolve().parents[1] / "player"
PLAYER_FILES = (
    "index.html",
    "player.css",
    "grading.js",
    "events.js",
    "glossary.js",
    "player.js",
    "questions.js",
)
_TOOL_ROOT = Path(__file__).resolve().parents[1]


class BuildRefusedError(RuntimeError):
    def __init__(self, report: Report) -> None:
        super().__init__("lesson failed verification; not building")
        self.report = report


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "lesson"


def _tool_state() -> tuple[str, bool, str]:
    def git(*args: str) -> str:
        proc = subprocess.run(["git", *args], cwd=_TOOL_ROOT, capture_output=True, text=True, check=False)
        return proc.stdout.strip() if proc.returncode == 0 else ""

    diff = git("diff", "HEAD")
    return git("rev-parse", "HEAD") or "unknown", bool(diff), diff


_LESSON_SQL = (
    "INSERT INTO lessons(slug, kind, created_at, tool_commit, tool_dirty, target_repo, target_commit, "
    "variant, depth, audio_on) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0) "
    "ON CONFLICT(slug) DO UPDATE SET kind=excluded.kind, created_at=excluded.created_at, "
    "tool_commit=excluded.tool_commit, tool_dirty=excluded.tool_dirty, target_repo=excluded.target_repo, "
    "target_commit=excluded.target_commit, variant=excluded.variant, depth=excluded.depth, "
    # What a previous build recorded about how it was made is not true of this one (run.py sets its own).
    "audio_on=0, prompt_hashes=NULL, models=NULL, seed=NULL, curriculum_id=NULL"
)


def _record(conn: sqlite3.Connection, repo: Path, lesson: Lesson, meta: dict[str, object], diff: str) -> None:
    """The lesson row is updated in place (its generation rows survive); every build is kept in learner.db."""
    dirty = bool(diff)
    target_commit = get_meta(conn, "indexed_commit")
    conn.execute(
        _LESSON_SQL,
        (
            meta["slug"],
            lesson.meta.source_type,
            meta["built_at"],
            meta["tool_commit"],
            int(dirty),
            str(repo),
            target_commit,
            lesson.meta.variant,
            lesson.meta.familiarity,
        ),
    )
    with closing(open_learner()) as learner:
        learner.execute(
            "INSERT INTO builds(build_id, project_id, lesson_slug, built_at, tool_commit, tool_dirty, "
            "tool_patch, target_commit) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                meta["build_id"],
                meta["project_id"],
                meta["slug"],
                meta["built_at"],
                meta["tool_commit"],
                int(dirty),
                diff or None,
                target_commit,
            ),
        )


def _refuse_unusable_views(repo: Path, views: dict[str, View], report: Report) -> None:
    """Refuse a build whose highlights would point at the wrong lines: a cited file that can't be read at
    its rev, or a working-tree file edited after adapt (its anchors were computed before the edit)."""
    for view in views.values():
        if not view.readable:
            report.error("staleness", view.path, f"cannot read {view.path} at {view.rev}; re-run adapt")
        elif view.rev.startswith("wt-"):
            current = read_file(repo, view.path, WORKTREE) or b""
            if rev_label(WORKTREE, current) != view.rev:
                report.error(
                    "staleness", view.path, f"{view.path} changed since adapt; run explain-this adapt again"
                )
    if not report.passed:
        raise BuildRefusedError(report)


def build(
    conn: sqlite3.Connection,
    repo: Path,
    lesson_data: dict[str, object],
    concepts: ConceptMap | None,
    slug: str,
    run_checks: bool = True,
    runner_overrides: dict[str, str] | None = None,
) -> Path:
    slug = slugify(slug)
    ctx = VerifyContext(
        store=conn,
        concepts=concepts,
        repo=repo,
        run_checks=run_checks,
        runner_overrides=runner_overrides or {},
    )
    report = verify(lesson_data, ctx)
    if not report.passed:
        raise BuildRefusedError(report)
    lesson = Lesson.model_validate(lesson_data)
    views, anchors = build_views(conn, repo, lesson)
    _refuse_unusable_views(repo, views, report)
    tool = _tool_state()  # one `git rev-parse` + `git diff` per build
    out = project_dir(repo) / "lessons" / slug
    (out / "work").mkdir(parents=True, exist_ok=True)
    meta: dict[str, object] = {
        "project_id": project_id(repo),
        "slug": slug,
        "title": lesson.meta.title,
        "build_id": uuid.uuid4().hex,
        "built_at": datetime.now(UTC).isoformat(),
        "tool_commit": tool[0],
        "stale": report.stale,
        "repo": repo.resolve().name,
        "repo_path": str(repo.resolve()),
    }
    payload = {
        "meta": meta,
        "lesson": lesson.model_dump(mode="json"),
        "views": {
            vid: {**{k: v for k, v in asdict(view).items() if k != "id"}, "role": file_role(view.path)}
            for vid, view in views.items()
        },
        "anchors": {k: asdict(a) for k, a in anchors.items()},
        "verified_questions": sorted(report.verified_questions),
    }
    (out / "lesson.js").write_text("window.EXPLAIN = " + json.dumps(payload) + ";\n", encoding="utf-8")
    for name in PLAYER_FILES:
        shutil.copyfile(PLAYER_DIR / name, out / name)
    (out / "work" / "verify.json").write_text(json.dumps(report.to_dict(), indent=2))
    _record(conn, repo, lesson, meta, tool[2])
    return out
