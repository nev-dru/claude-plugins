import json
from pathlib import Path

from explain_this.config import STAGES
from explain_this.llm import Ask, Caller
from explain_this.paths import store_path
from explain_this.pipeline.run import run_lesson
from tests.model_fakes import ScriptedAsker
from tests.pipeline_fakes import route
from tests.test_build import payload
from tests.test_run import setup


def test_every_lesson_opens_with_the_big_picture(tmp_path: Path) -> None:
    repo, intake, scope, cfg, conn = setup(tmp_path)
    asker = ScriptedAsker({s: [route(conn)] for s in STAGES})
    lesson = payload(
        run_lesson(intake, scope, Caller(asker, store_path(repo), cfg.pipeline), cfg, out=lambda _: None)
    )["lesson"]
    first = lesson["steps"][0]
    assert (first["id"], first["kind"], first["introduces"], first["uses"]) == ("s0", "overview", [], [])
    assert [s["id"] for s in lesson["steps"][1:]] == ["s1", "s2"]
    ask = next(a.user for a in asker.asks if a.stage == "big_picture")
    assert "# The change" in ask and "# Route through the lesson" in ask and "s1 " in ask and "s2 " in ask
    assert asker.count("novice") == 2  # the big picture names later concepts on purpose: no novice pass


def test_a_rejected_big_picture_leaves_the_lesson_without_one(tmp_path: Path) -> None:
    repo, intake, scope, cfg, conn = setup(tmp_path)
    base = route(conn)

    def reply(ask: Ask) -> str:
        if ask.stage == "review" and "The big picture" in ask.user:
            labels = [
                line.split(":")[0]
                for line in ask.user.splitlines()
                if line.startswith(("sentence ", "claim "))
            ]
            return json.dumps({"items": [{"item": x, "verdict": "wrong", "note": "no"} for x in labels]})
        return base(ask)

    lines: list[str] = []
    asker = ScriptedAsker({s: [reply] for s in STAGES})
    lesson = payload(
        run_lesson(intake, scope, Caller(asker, store_path(repo), cfg.pipeline), cfg, out=lines.append)
    )["lesson"]
    assert [s["id"] for s in lesson["steps"]] == ["s1", "s2"]
    assert any("note: big picture left out:" in line for line in lines)


def test_a_big_picture_the_model_cannot_write_is_left_out(tmp_path: Path) -> None:
    """Final review 2: the big picture is additive; a model error there never fails the run."""
    repo, intake, scope, cfg, conn = setup(tmp_path)
    base = route(conn)
    asker = ScriptedAsker(
        {s: [lambda a: "not json" if a.stage == "big_picture" else base(a)] for s in STAGES}
    )
    lines: list[str] = []
    folder = run_lesson(intake, scope, Caller(asker, store_path(repo), cfg.pipeline), cfg, out=lines.append)
    assert [s["id"] for s in payload(folder)["lesson"]["steps"]] == ["s1", "s2"]
    assert any("note: big picture left out:" in line for line in lines)
