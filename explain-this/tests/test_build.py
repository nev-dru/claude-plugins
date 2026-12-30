import copy
import json
from pathlib import Path
from typing import Any

import pytest

from explain_this.build_lesson import PLAYER_FILES, BuildRefusedError, build, slugify
from explain_this.cli import main
from explain_this.models import ConceptMap
from explain_this.paths import project_dir
from explain_this.store.db import open_learner
from tests.lesson_factory import make_store_and_lesson


def payload(folder: Path) -> Any:
    text = (folder / "lesson.js").read_text()
    assert text.startswith("window.EXPLAIN = ") and text.rstrip().endswith(";")
    return json.loads(text.removeprefix("window.EXPLAIN = ").rstrip().removesuffix(";"))


def test_slugify() -> None:
    assert slugify("Adding discounts to checkout!") == "adding-discounts-to-checkout"
    assert slugify("   ") == "lesson"


def test_build_writes_self_contained_folder(tmp_path: Path) -> None:
    repo, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    out = build(conn, repo, lesson, ConceptMap.model_validate(concepts), "discounts", run_checks=False)
    assert out == project_dir(repo) / "lessons" / "discounts"
    for name in (*PLAYER_FILES, "lesson.js", "work/verify.json"):
        assert (out / name).exists(), name
    data = payload(out)
    meta: Any = lesson["meta"]
    assert data["meta"]["slug"] == "discounts" and data["lesson"]["meta"]["title"] == meta["title"]
    assert data["anchors"] and data["views"]
    row = conn.execute(
        "SELECT kind, target_repo, target_commit, tool_commit FROM lessons WHERE slug='discounts'"
    )
    kind, target_repo, target_commit, tool_commit = row.fetchone()
    assert kind == "code" and target_repo == str(repo) and target_commit and tool_commit


def test_build_refuses_a_failing_lesson(tmp_path: Path) -> None:
    repo, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    broken: Any = copy.deepcopy(lesson)
    broken["steps"].reverse()
    with pytest.raises(BuildRefusedError) as exc:
        build(conn, repo, broken, ConceptMap.model_validate(concepts), "bad", run_checks=False)
    assert not exc.value.report.passed
    assert not (project_dir(repo) / "lessons" / "bad" / "lesson.js").exists()


def test_rebuild_keeps_the_lesson_row_and_its_steps(tmp_path: Path) -> None:
    """One logical lesson per slug; a rebuild must not cascade-delete its generation rows."""
    repo, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    build(conn, repo, lesson, ConceptMap.model_validate(concepts), "again", run_checks=False)
    lesson_id = conn.execute("SELECT id FROM lessons WHERE slug='again'").fetchone()[0]
    conn.execute("INSERT INTO lesson_steps(lesson_id, ord, step_key) VALUES (?, 0, 's1')", (lesson_id,))
    build(conn, repo, lesson, ConceptMap.model_validate(concepts), "again", run_checks=False)
    assert [r[0] for r in conn.execute("SELECT id FROM lessons WHERE slug='again'")] == [lesson_id]
    assert conn.execute("SELECT count(*) FROM lesson_steps").fetchone()[0] == 1


def test_rebuild_clears_what_the_previous_build_recorded_about_itself(tmp_path: Path) -> None:
    """A hand-written rebuild must not inherit a model run's prompts and models."""
    repo, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    build(conn, repo, lesson, ConceptMap.model_validate(concepts), "again", run_checks=False)
    conn.execute(
        "UPDATE lessons SET prompt_hashes='{}', models='[]', audio_on=1, seed='s' WHERE slug='again'"
    )
    build(conn, repo, lesson, ConceptMap.model_validate(concepts), "again", run_checks=False)
    row = conn.execute(
        "SELECT prompt_hashes, models, audio_on, seed FROM lessons WHERE slug='again'"
    ).fetchone()
    assert tuple(row) == (None, None, 0, None)


def test_every_build_is_recorded_and_stamped_into_lesson_js(tmp_path: Path) -> None:
    """Events carry meta.build_id; the builds table maps it to the tool commit (report --by commit)."""
    repo, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    metas = [
        payload(build(conn, repo, lesson, ConceptMap.model_validate(concepts), "again", run_checks=False))[
            "meta"
        ]
        for _ in range(2)
    ]
    rows = open_learner().execute(
        "SELECT build_id, project_id, lesson_slug, built_at, tool_commit FROM builds ORDER BY built_at"
    )
    assert [tuple(r) for r in rows] == [
        (m["build_id"], m["project_id"], "again", m["built_at"], m["tool_commit"]) for m in metas
    ]
    assert metas[0]["build_id"] != metas[1]["build_id"]


def test_build_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, _, lesson, concepts = make_store_and_lesson(tmp_path)
    (tmp_path / "lesson.json").write_text(json.dumps(lesson))
    (tmp_path / "concepts.json").write_text(json.dumps(concepts))
    assert main(["adapt", "--repo", str(repo)]) == 0
    assert (
        main(["build", str(tmp_path / "lesson.json"), "--repo", str(repo), "--no-run", "--slug", "cli"]) == 0
    )
    assert "lessons/cli/index.html" in capsys.readouterr().out


def test_lesson_js_says_which_repo_and_what_kind_of_file(tmp_path: Path) -> None:
    repo, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    data = payload(build(conn, repo, lesson, ConceptMap.model_validate(concepts), "where", run_checks=False))
    assert data["meta"]["repo"] == repo.resolve().name and data["meta"]["repo_path"] == str(repo.resolve())
    assert {v["role"] for v in data["views"].values()} <= {"code", "test", "test data", "docs", "config"}
