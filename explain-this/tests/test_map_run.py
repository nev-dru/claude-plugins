"""`explain-this map`, and `explain-this run` drawing the map first, through the command line with canned
answers. Intent: "Running Explain This on a change of any size opens one page
first, the change map", which "puts every changed file in exactly one area or in a named list of files not
read"; "The scope line shows the number of calls and the highest cost before asking to continue. Finished
areas are cached, and a run that stops at the limit still opens a page that names the unfinished areas";
a reason may come from "reasons passed in by the AI session". The project's own rule: a file that looks
like a secret is never sent to a model."""

import json
import re
from pathlib import Path

import pytest

from explain_this import cli
from explain_this.cli import main
from explain_this.llm import Ask
from explain_this.paths import project_dir
from tests.map_fakes import (
    CHECKOUT_AREA,
    CHECKOUT_FILES,
    REST_AREA,
    REST_FILES,
    SESSION_WORDS,
    draw,
    map_shop,
    page_data,
    page_folder,
    py_shop_route,
    route,
    settings,
    stopped,
)
from tests.model_fakes import answered_by
from tests.pipeline_fakes import py_shop

RERUN = "Run the same command again to continue: finished model calls are cached."


def test_every_changed_file_is_in_exactly_one_area_or_in_the_list_of_files_not_read(tmp_path: Path) -> None:
    repo, conn = map_shop(tmp_path)
    code, _ = draw(repo, route(conn), "--yes")
    data = page_data(repo)
    assert code == 0
    assert [(a["title"], [f["path"] for f in a["files"]]) for a in data["areas"]] == [
        (CHECKOUT_AREA, CHECKOUT_FILES),
        (REST_AREA, REST_FILES),
    ]
    assert data["not_read"] == [
        {"path": ".env", "reason": "looks like a secret (keys, credentials, .env); never indexed or sent"}
    ]
    assert data["totals"]["files"] == 10  # the nine read and the one not read
    assert (page_folder(repo) / "index.html").is_file()


def test_a_file_that_looks_like_a_secret_is_never_sent_to_the_model(tmp_path: Path) -> None:
    repo, conn = map_shop(tmp_path)
    _, requests = draw(repo, route(conn), "--yes")
    assert len(requests) == 3
    assert not [r for r in requests if "SHOP_COUPON=" in r]  # the line `.env` gains


def test_the_calls_and_highest_cost_are_shown_before_asking_and_nothing_is_sent_without_a_yes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nine files may make three areas, so four calls. Each may be asked twice, and files left out of every
    area make one more, asked twice too: six more. An area's call likely sends 2,000 tokens besides ours
    at $2 a million and answers with 1,500 at $10, $0.019, so three cost more than $0.057. The highest asks
    each twice, with 6,000 tokens besides ours and 3,000 in answer, $0.042, so eight cost more than $0.33.
    Without `--yes` and without a terminal, the run ends there."""
    repo, conn = map_shop(tmp_path)
    code, requests = draw(repo, route(conn))
    out, err = capsys.readouterr()
    scope, cost = out.splitlines()
    assert code == 2 and requests == [] and "--yes" in err
    assert scope.startswith("Explaining commit ")
    line = re.fullmatch(
        r"Change map: up to 4 model calls, and up to 6 more if answers fail their checks\. "
        r"Likely cost about \$(\d+\.\d\d); highest \$(\d+\.\d\d), at list prices\.",
        cost,
    )
    assert line is not None, cost
    likely, highest = float(line[1]), float(line[2])
    assert 0.057 < likely < 0.20 and 0.33 < highest < 1.00


def test_the_highest_cost_shown_is_the_limit_when_the_calls_could_cost_more(
    tmp_path: Path, _explain_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings(_explain_home, "[pipeline]\nmax_cost_usd = 0.05\n")
    repo, conn = map_shop(tmp_path)
    draw(repo, route(conn))
    assert capsys.readouterr().out.splitlines()[1] == (
        "Change map: up to 4 model calls, and up to 6 more if answers fail their checks. Likely cost about "
        "$0.05; highest $0.05, at list prices: your limit, where the run stops and the map names any area "
        "left unfinished."
    )


def test_the_most_calls_shown_hold_an_area_for_files_the_model_left_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both sortings leave `settings.toml` out of the three areas there may be, so it gets a fourth, and no
    area's sentences cite anything, so each area is asked for twice: ten calls."""
    repo, _ = map_shop(tmp_path)
    folders = {"The shop": ["shop/", "tests/"], "The read-me": ["README.md"], "The plan": ["docs/"]}
    areas = [{"title": title, "files": files} for title, files in folders.items()]
    uncited = {"what": [{"text": "It adds coupons.", "citations": []}], "after": [], "edit": []}
    area = {**uncited, "why": {"text": "Probably for sales.", "source": "guess"}}

    def reply(ask: Ask) -> str:
        return json.dumps({"title": "Coupons", "areas": areas} if ask.stage == "map_areas" else area)

    _, requests = draw(repo, reply, "--yes")
    assert "up to 4 model calls, and up to 6 more" in capsys.readouterr().out
    assert len(requests) == 4 + 6
    notes = [a["note"] for a in page_data(repo)["areas"]]
    assert len(notes) == 4 and not [n for n in notes if "stopped" in n]


def test_a_second_run_asks_the_model_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, conn = map_shop(tmp_path)
    draw(repo, route(conn), "--yes")
    capsys.readouterr()
    code, requests = draw(repo, route(conn), "--yes")
    assert code == 0 and requests == []
    assert (
        "Change map: every answer is already cached, so no model call is needed." in capsys.readouterr().out
    )
    assert page_data(repo)["usage"] == {"calls": 3, "cached": 3, "cost_usd": 0.0}


def test_a_run_that_stops_at_the_limit_builds_the_page_and_names_the_unfinished_area(
    tmp_path: Path, _explain_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The unfinished area keeps what code found: its files and what merging changes."""
    repo, _, code = stopped(tmp_path, _explain_home)
    assert code == 1
    assert f"1 area(s) unfinished: {REST_AREA}\n{RERUN}" in capsys.readouterr().err
    assert (page_folder(repo) / "index.html").is_file()
    first, second = page_data(repo)["areas"]
    assert first["finished"] is True and len(first["what"]) == 2
    assert second["finished"] is False and second["what"] == [] and second["why"] is None
    assert second["note"] == "the run stopped at its cost limit before this area was written"
    assert [f["path"] for f in second["files"]] == REST_FILES
    assert [s["text"] for s in second["surface"]] == [
        "Adds 1 setting: `checkout.coupons`.",
        "Updates a lock file.",
    ]


def test_running_again_after_a_stop_asks_only_for_the_unfinished_area(
    tmp_path: Path, _explain_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, conn, _ = stopped(tmp_path, _explain_home)
    capsys.readouterr()
    code, requests = draw(repo, route(conn), "--yes")
    assert code == 0
    assert len(requests) == 1 and f"Title: {REST_AREA}" in requests[0]
    assert (
        "Change map: 1 model call (2 more already cached), and up to 1 more if answers fail their checks."
        in capsys.readouterr().out
    )
    assert [a["finished"] for a in page_data(repo)["areas"]] == [True, True]


def test_reasons_the_session_passed_in_reach_the_area_and_are_shown_as_its_own_words(tmp_path: Path) -> None:
    repo, conn = map_shop(tmp_path)
    reasons = tmp_path / "reasons.md"
    reasons.write_text(SESSION_WORDS + "\n")
    _, requests = draw(repo, route(conn, "session"), "--yes", "--reasons", str(reasons))
    assert len([r for r in requests if SESSION_WORDS in r]) == 2  # each area's call, not the sorting call
    assert page_data(repo)["areas"][0]["why"] == {
        "text": "Marketing asked for codes it can hand out at events.",
        "source": {
            "kind": "session",
            "label": "the session that wrote this change, in its own words (not checked against the code)",
            "quote": SESSION_WORDS,
            "place": None,
        },
    }


def test_a_blind_spot_points_at_changed_lines_only_when_it_found_some(tmp_path: Path) -> None:
    """The fixture change looks no name up at run time; its secret-like file is listed on the page."""
    repo, conn = map_shop(tmp_path)
    draw(repo, route(conn), "--yes")
    blind = {s["text"].split(". ")[0]: s for s in page_data(repo)["blind"]}
    assert blind["Names chosen while the program runs"]["text"].endswith("so what it reaches is missing.")
    assert blind["Names chosen while the program runs"]["places"] == []
    assert "Files not read" in blind


def test_the_map_opens_in_the_browser_when_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    repo, conn = map_shop(tmp_path)
    with answered_by(route(conn)):
        assert main(["map", "--repo", str(repo), "--yes", "--open", "--map-slug", "shop"]) == 0
    assert opened == [(page_folder(repo) / "index.html").as_uri()]


def test_run_says_what_the_map_and_the_lesson_may_cost_together_before_asking(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The map's own highest cost is a fraction of what `run` may spend: the lesson after it runs up to
    the limit, $3.00 unless the settings say otherwise."""
    repo, _, _ = py_shop(tmp_path)
    assert main(["run", "--repo", str(repo)]) == 2  # no terminal to ask on
    _, cost, both = capsys.readouterr().out.splitlines()
    assert cost.startswith("Change map: up to ")
    assert both == "Then the lesson. The map and the lesson together stop at $3.00, your limit."


def test_run_draws_the_map_before_it_writes_the_lesson(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _, conn = py_shop(tmp_path)
    argv = ["run", "--repo", str(repo), "--yes", "--no-open", "--map-slug", "map", "--slug", "lesson"]
    with answered_by(py_shop_route(conn)) as asks:
        assert main([*argv, "--goal", "understand", "--familiarity", "somewhat", "--minutes", "6"]) == 0
    lessons = project_dir(repo) / "lessons"
    built = [line for line in capsys.readouterr().out.splitlines() if line.startswith("built ")]
    assert built == [f"built {lessons / 'map' / 'index.html'}", f"built {lessons / 'lesson' / 'index.html'}"]
    assert [ask.stage for ask in asks[:3]] == ["map_areas", "map_area", "concept_map"]
