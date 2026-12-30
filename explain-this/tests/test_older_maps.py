"""Maps drawn by an older version of explain-this. Intent, from a reported flaw: "a map drawn by an older
version must be drawn again before it can open lessons"."""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from explain_this.adapters.git import EMPTY_TREE
from explain_this.changemap.lessons import Shelf
from explain_this.changemap.model import ChangeMap
from explain_this.changemap.older import OlderMapError, with_range
from tests.area_fakes import learn, lesson_folder, two_areas
from tests.cdp import CHROME, Browser
from tests.map_fakes import page_data, page_folder
from tests.test_map_lesson_page import READY, SAYS, press
from tests.test_plugin import serving

DRAW_AGAIN = "Draw it again with explain"


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def make_older(repo: Path) -> None:
    """Take from the fixture's map what versions before 0.2.0 did not write: the change's range,
    the areas' keys, and the two scripts that ask for lessons."""
    data = page_data(repo)
    del data["rev_range"]
    for area in data["areas"]:
        del area["key"]
    folder = page_folder(repo)
    (folder / "work" / "map.json").write_text(json.dumps(data, indent=2))
    (folder / "map-data.js").write_text("window.EXPLAIN_MAP = " + json.dumps(data) + ";\n")
    for script in ("mapdesk.js", "map-lessons.js"):
        (folder / script).unlink()
        page = folder / "index.html"
        page.write_text(page.read_text().replace(f'<script src="{script}"></script>\n', ""))


def uncommitted(repo: Path) -> None:
    git(repo, "reset", "-q", "--soft", "HEAD~1")


@pytest.mark.parametrize("before", [lambda _: None, uncommitted], ids=["a commit", "uncommitted changes"])
def test_a_lesson_is_made_from_an_older_map(tmp_path: Path, before: Callable[[Path], None]) -> None:
    repo, conn = two_areas(tmp_path, before)
    drawn = page_data(repo)
    make_older(repo)
    code, asks = learn(repo, conn, "a1", "--yes")
    assert code == 0 and asks and (lesson_folder(repo, "a1") / "index.html").is_file()
    assert page_data(repo) == drawn  # as if this version had drawn it


def test_an_older_map_of_uncommitted_changes_edited_since_opens_no_lesson(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, conn = two_areas(tmp_path, uncommitted)
    make_older(repo)
    with (repo / "shop" / "pricing.py").open("a") as pricing:
        pricing.write("# one more line\n")
    code, asks = learn(repo, conn, "a1", "--yes")
    assert (code, asks) == (2, []) and DRAW_AGAIN in capsys.readouterr().err


def test_the_change_of_an_older_map_is_told_from_its_commits_whatever_has_moved_since(tmp_path: Path) -> None:
    repo, _ = two_areas(tmp_path)
    make_older(repo)
    cmap = Shelf.of(repo).read_map("shop")
    assert cmap is not None
    first, last = git(repo, "rev-parse", "HEAD~1"), git(repo, "rev-parse", "HEAD")
    git(repo, "commit", "-q", "--allow-empty", "-m", "later work")

    def drawn(change: str, head: str) -> ChangeMap:
        return cmap.model_copy(update={"change": change, "head": head[:7]})

    of_last = drawn(f'commit {last[:7]}: "Cap discounts"', last)
    assert with_range(repo, "shop", of_last).rev_range == f"{first}..{last}"
    of_first = drawn(f"commit {first[:7]}", first)
    assert with_range(repo, "shop", of_first).rev_range == f"{EMPTY_TREE}..{first}"
    typed = drawn("HEAD~1..HEAD", last)  # by now another change
    assert with_range(repo, f"map-{first[:7]}-{last[:7]}", typed).rev_range == f"{first}..{last}"
    for slug, untold in (
        ("shop", typed),  # a folder the reader named
        (f"map-{first[:7]}-0000000", drawn("HEAD~1..HEAD", "0000000")),  # commits git has no more
    ):
        with pytest.raises(OlderMapError, match=DRAW_AGAIN):
            with_range(repo, slug, untold)


@pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome not installed")
def test_the_served_page_of_an_older_map_offers_a_lesson_at_its_price(
    tmp_path: Path, browser: Browser
) -> None:
    repo, _ = two_areas(tmp_path)
    make_older(repo)
    with serving(repo, "--port", "0") as address:
        browser.open(address, ready=READY)
        press(browser, "Make a lesson")
        browser.wait_for(SAYS.format("This lesson takes up to 24 model calls"))
