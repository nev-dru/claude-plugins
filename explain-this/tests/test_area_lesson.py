"""`explain-this run --area`: a lesson on one area of a change map, through the command line with canned
answers. Intent: "Each area of the change map opens a lesson about that area only, made when
the reader asks for it, with 3 or 6 steps, questions and accuracy checks. It can be started from the served
page and with a command flag. It shows the number of calls and highest cost first, and
no model call happens before the reader says yes. The map marks which areas have a lesson and which lessons
are finished. A later area's lesson can build on ideas an earlier one taught in the same change." The served
page is tested in test_desk.py and test_map_lesson_page.py."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from explain_this.arealesson import AreaError, find_area
from explain_this.changemap.lessons import area_key
from explain_this.changemap.model import Area, ChangeMap
from explain_this.cli import main
from explain_this.llm import Ask
from explain_this.paths import project_id
from explain_this.pipeline.concepts import change_units
from tests.area_fakes import (
    CHECKOUT_FILES,
    PRICING_FILES,
    learn,
    lesson_data,
    lesson_folder,
    lesson_route,
    two_areas,
)
from tests.map_fakes import map_shop, page_data, page_folder, settings
from tests.model_fakes import CALL_USD, answered_by
from tests.pipeline_fakes import CALL_TOTAL, RAISE

PRICE = re.compile(
    r"This lesson takes up to (\d+) model calls?, and up to (\d+) more if answers fail their checks\. "
    r"Likely cost about \$(\d+\.\d\d); highest \$(\d+\.\d\d), at list prices(: your limit, .*)?\."
)
FREE = "This lesson needs no model call: every answer is already cached."


def price(capsys: pytest.CaptureFixture[str]) -> tuple[int, int, float, float]:
    """The price line just printed: calls, calls more, likely and highest cost."""
    found = [m for line in capsys.readouterr().out.splitlines() if (m := PRICE.fullmatch(line))]
    calls, more, likely, highest, _ = found[-1].groups()
    return int(calls), int(more), float(likely), float(highest)


def marks(repo: Path) -> dict[str, dict[str, object]]:
    """What the map's page is given to show beside its areas."""
    text = (page_folder(repo) / "map-lessons.js").read_text()
    data = json.loads(text.removeprefix("window.EXPLAIN_LESSONS = ").rstrip(";\n"))
    assert data["map"] == "shop"
    return data["marks"]


def read_to_the_end(repo: Path, area: str, tmp_path: Path) -> None:
    """The reader took the lesson from disk, exported their answers, and imports them."""
    folder = lesson_folder(repo, area)
    build = json.loads((folder / "lesson.js").read_text().split("=", 1)[1].strip().rstrip(";"))["meta"]
    event = {
        "client_id": f"end-{build['build_id']}",
        "ts": "2026-12-27T10:00:00Z",
        "session_id": "s",
        "lesson_slug": folder.name,
        "build": build["build_id"],
        "kind": "session_end",
        "payload": {},
    }
    feedback = tmp_path / "feedback.json"
    feedback.write_text(json.dumps({"project_id": project_id(repo), "events": [event]}))
    assert main(["import", str(feedback)]) == 0


def test_the_lesson_is_shown_and_teaches_the_changed_code_of_its_area_only(tmp_path: Path) -> None:
    repo, conn = two_areas(tmp_path)
    code, asks = learn(repo, conn, "a1", "--yes")
    assert code == 0
    [concepts] = [a.user for a in asks if a.stage == "concept_map"]
    assert RAISE in concepts and CALL_TOTAL not in concepts  # pricing.py's change, not checkout.py's
    data = lesson_data(repo, "a1")
    assert [s["path"] for s in data["meta"]["sources"]] == PRICING_FILES
    taught = [c["unit_id"] for s in data["steps"] for g in s["segments"] for c in g["target"]]
    assert taught and not [u for u in taught if not u.startswith("shop/pricing.py::")]
    assert (len(data["steps"]), len(data["questions"])) == (2, 3)  # the big picture and one idea


def test_the_calls_and_highest_cost_come_first_and_nothing_is_sent_without_a_yes(
    tmp_path: Path, _explain_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Six steps are one call for the ideas, three a step (write, review, a new reader's pass), and five for
    the big picture and its review, the questions, the glossary and its review: 24. Asked again: the ideas
    once, each step four times (its rewrite can be asked for twice), and three of the last five: 28. Those
    52 calls each send up to 6,000 tokens besides ours at $2 a million, and their answers at twice the usual
    length are some 80,000 tokens at $10, so the highest is above $1.40. Three steps are 15 and 16. Without
    `--yes` and a terminal the run ends there."""
    settings(_explain_home, "[pipeline]\nmax_cost_usd = 100\n")
    repo, conn = two_areas(tmp_path)
    code, asks = learn(repo, conn, "a1")
    calls, more, likely, highest = price(capsys)
    assert (code, asks, calls, more) == (2, [], 24, 28)
    assert 0 < likely < highest and highest > 1.40
    code, asks = learn(repo, conn, "a1", "--minutes", "3")
    assert (code, asks, *price(capsys)[:2]) == (2, [], 15, 16)
    assert not lesson_folder(repo, "a1").exists() and marks(repo) == {}


def test_after_a_stop_at_the_limit_the_price_is_what_is_left(
    tmp_path: Path, _explain_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The ideas and the one step were answered before the stop. What is left is the big picture and its
    review, the questions, the glossary and its review."""
    repo, conn = two_areas(tmp_path)
    settings(_explain_home, f"[pipeline]\nmax_cost_usd = {4 * CALL_USD}\nconcurrency = 1\n")
    code, asks = learn(repo, conn, "a1", "--yes")
    out, err = capsys.readouterr()
    assert code == 1 and "stopped at the cost limit" in err and "highest $0.04" in out
    assert [a.stage for a in asks] == ["concept_map", "write_step", "review", "novice"]
    learn(repo, conn, "a1")
    assert price(capsys)[0] == 5


def test_a_lesson_never_makes_more_calls_than_its_price_named(
    tmp_path: Path, _explain_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The five calls of the ending are named, and three more if answers fail their checks. This glossary
    cites no code, so its review is not asked for; each of the other four is unreadable twice before it is
    right, which takes twelve. Trying again goes on from there, each time within the calls it names, until
    the lesson is made."""
    repo, conn = two_areas(tmp_path)
    settings(_explain_home, f"[pipeline]\nmax_cost_usd = {4 * CALL_USD}\nconcurrency = 1\n")
    learn(repo, conn, "a1", "--yes")
    settings(_explain_home, "[pipeline]\nconcurrency = 1\n")
    capsys.readouterr()
    answer = lesson_route(conn)

    def third_time_right(ask: Ask) -> str:
        return answer(ask) if "(attempt 2 of 3)" in ask.user else "{}"

    made: list[tuple[int, int]] = []  # calls made, and the most named
    code = 1
    while code and len(made) < 5:
        with answered_by(third_time_right) as asks:
            code = main(
                ["run", "--repo", str(repo), "--no-open", "--map-slug", "shop", "--area", "a1", "--yes"]
            )
        out, err = capsys.readouterr()
        named = PRICE.search(out)
        assert named is not None
        made.append((len(asks), int(named[1]) + int(named[2])))
        assert code == 0 or f"stopped at the most model calls it was shown to take, {made[-1][1]}" in err
    assert code == 0 and made[0] == (8, 8)
    assert sum(calls for calls, _ in made) == 12 and all(calls <= most for calls, most in made)


def test_a_second_run_costs_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, conn = two_areas(tmp_path)
    learn(repo, conn, "a1", "--yes")
    learn(repo, conn, "a2", "--yes")
    capsys.readouterr()
    code, asks = learn(repo, conn, "a1", "--yes")
    assert (code, asks) == (0, []) and FREE in capsys.readouterr().out


def test_a_later_lesson_builds_on_what_an_earlier_one_taught(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, conn = two_areas(tmp_path)
    learn(repo, conn, "a1", "--yes")
    capsys.readouterr()
    code, asks = learn(repo, conn, "a2", "--yes")
    out = capsys.readouterr().out
    assert code == 0 and "It may build on your lesson on Capped discounts." in out
    assert "concepts: 1, steps: 1, questions: 3" in out  # its own; the earlier lesson's are not counted
    [concepts] = [a.user for a in asks if a.stage == "concept_map"]
    assert "- discount_rule: Discount rule. A discount is a percentage from 0 to 50" in concepts
    data = lesson_data(repo, "a2")
    assert data["known_concepts"] == ["discount_rule"]
    assert [s["introduces"] for s in data["steps"]] == [[], ["discounted_checkout"]]
    assert data["meta"]["builds_on"] == [
        {"slug": lesson_folder(repo, "a1").name, "title": "Capped discounts", "ideas": ["Discount rule"]}
    ]
    assert {g["term"]: g["taught_in"] for g in data["glossary"]} == {
        "Discounted checkout": "",
        "Discount rule": "Capped discounts",
        "cents": "",
    }


def test_the_first_lesson_builds_on_nothing(tmp_path: Path) -> None:
    repo, conn = two_areas(tmp_path)
    _, asks = learn(repo, conn, "a1", "--yes")
    assert not [a for a in asks if "Already taught" in a.user]
    assert lesson_data(repo, "a1")["meta"]["builds_on"] == []


def test_the_map_marks_a_lesson_once_made_and_once_finished(tmp_path: Path) -> None:
    repo, conn = two_areas(tmp_path)
    assert marks(repo) == {}
    learn(repo, conn, "a1", "--yes")
    made = {"slug": lesson_folder(repo, "a1").name, "steps": 2, "finished": False}
    assert marks(repo) == {"a1": made}
    read_to_the_end(repo, "a1", tmp_path)
    assert marks(repo) == {"a1": {**made, "finished": True}}


def test_the_same_lesson_built_again_stays_finished(tmp_path: Path) -> None:
    repo, conn = two_areas(tmp_path)
    learn(repo, conn, "a1", "--yes")
    read_to_the_end(repo, "a1", tmp_path)
    learn(repo, conn, "a1", "--yes")
    assert marks(repo)["a1"]["finished"] is True


def test_the_area_can_be_named_by_its_number_and_a_wrong_name_lists_the_areas(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, conn = two_areas(tmp_path)
    capsys.readouterr()
    assert learn(repo, conn, "2")[0] == 2
    assert "Area a2: Discounts at checkout (3 changed files)." in capsys.readouterr().out
    assert learn(repo, conn, "a7", "--yes") == (2, [])
    err = capsys.readouterr().err
    assert "no area a7" in err and "a1  Capped discounts" in err and "a2  Discounts at checkout" in err


def test_without_a_map_the_reader_is_told_to_draw_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, conn = two_areas(tmp_path)
    shutil.rmtree(page_folder(repo))
    assert learn(repo, conn, "a1", "--yes") == (2, [])
    assert "Draw it with explain-this map" in capsys.readouterr().err


def test_a_range_the_named_map_was_not_drawn_of_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, conn = two_areas(tmp_path)
    assert learn(repo, conn, "a1", "HEAD~1..HEAD")[0] == 2  # the map's own change: asked about, not refused
    assert "Area a1: Capped discounts" in capsys.readouterr().out
    assert learn(repo, conn, "a1", "HEAD..HEAD~1", "--yes") == (2, [])
    assert "is of another change than HEAD..HEAD~1" in capsys.readouterr().err


def test_an_area_edited_since_its_map_was_drawn_is_refused_and_the_other_is_not(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A lesson on edited code would not be the one whose area the reader picked."""

    def uncommitted(repo: Path) -> None:
        subprocess.run(["git", "reset", "-q", "--soft", "HEAD~1"], cwd=repo, check=True)

    repo, conn = two_areas(tmp_path, before=uncommitted)
    pricing = repo / "shop" / "pricing.py"
    pricing.write_text(pricing.read_text().replace("MAX_DISCOUNT_PERCENT = 50", "MAX_DISCOUNT_PERCENT = 40"))
    assert learn(repo, conn, "a1", "--yes") == (2, [])
    assert "edited after the map was drawn" in capsys.readouterr().err
    assert learn(repo, conn, "a2")[0] == 2
    assert "Area a2: Discounts at checkout" in capsys.readouterr().out


def test_an_area_of_lock_files_and_test_data_has_nothing_to_teach(tmp_path: Path) -> None:
    _, conn = map_shop(tmp_path)
    units = change_units(conn)
    assert area_key(units, ["uv.lock", "tests/fixtures/carts/big.json"]) == ""
    assert area_key(units, ["uv.lock", "settings.toml"]) != ""
    area = Area(id="a1", title="Lock file", files=[], finished=True)
    empty = {"files": 0, "added": 0, "removed": 0}
    cmap = ChangeMap.model_validate(
        {
            **dict.fromkeys(("title", "change", "head", "repo", "editor", "built_at"), "x"),
            "totals": empty,
            "areas": [area],
            "not_read": [],
        }
    )
    with pytest.raises(AreaError, match="nothing to teach from"):
        find_area(cmap, "a1")


def test_drawing_a_map_names_each_area_as_the_flag_takes_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _ = two_areas(tmp_path)
    out = capsys.readouterr().out
    assert "explain-this run --area ID\n  a1  Capped discounts\n  a2  Discounts at checkout\n" in out
    files = [[f["path"] for f in a["files"]] for a in page_data(repo)["areas"]]
    assert files == [PRICING_FILES, CHECKOUT_FILES]
