"""The change map's page in a browser, opened from disk. Intent: it
"opens one page first, the change map", with the areas "most important first" with
the number of changed files beside each, and for the open area what it does, why with its source, its blast
radius, what acts differently after merging and where to edit by hand; "Every file and line opens in the
reader's editor"; "a run that stops at the limit still opens a page that names the unfinished areas";
"No questions on the map"."""

from pathlib import Path
from urllib.parse import quote

from tests.cdp import Browser
from tests.map_fakes import (
    CHECKOUT_AREA,
    REST_AREA,
    draw,
    map_shop,
    page_folder,
    route,
    settings,
    stopped,
)

READY = "!!document.querySelector('#main h2')"
TEXTS = "[...document.querySelectorAll({0!r})].map(n => n.textContent)"
HREF = "[...document.querySelectorAll('#main a')].find(a => a.textContent === {0!r}).getAttribute('href')"
PICK = "[...document.querySelectorAll('#areas a')].find(a => a.textContent.startsWith({0!r})).click()"
ASKING = "document.querySelectorAll('#main input, #main textarea, #main select, #main button, #main form')"


def shown(browser: Browser, tmp_path: Path, why: str = "commit") -> Path:
    """Draw the fixture change's map and open its page from disk. Returns the repository."""
    repo, conn = map_shop(tmp_path)
    assert draw(repo, route(conn, why), "--yes")[0] == 0
    browser.open((page_folder(repo) / "index.html").as_uri(), ready=READY)
    return repo


def pick(browser: Browser, title: str) -> None:
    browser.js(PICK.format(title))
    browser.wait_for(f"document.querySelector('#main h2').textContent === {title!r}")


def test_the_page_lists_the_areas_in_order_and_opens_on_the_first(browser: Browser, tmp_path: Path) -> None:
    shown(browser, tmp_path)
    assert browser.js("document.getElementById('title').textContent") == "Add coupon codes to checkout"
    assert browser.js(TEXTS.format("#totals span")) == [
        "10 files",
        "78 lines added",
        "4 removed",
        "1 file not read",
    ]
    assert browser.js(TEXTS.format("#areas .name")) == [CHECKOUT_AREA, REST_AREA, "Files not read"]
    assert browser.js(TEXTS.format("#areas .count")) == ["5", "4", "1"]
    assert browser.js("document.querySelector('#main h2').textContent") == CHECKOUT_AREA
    assert not [m for m in browser.console if "Content Security Policy" in m]


def test_an_area_shows_its_five_rows_and_the_source_of_its_reason(browser: Browser, tmp_path: Path) -> None:
    shown(browser, tmp_path)
    assert browser.js(TEXTS.format("#main .row h3")) == [
        "What it does",
        "Why",
        "Blast radius",
        "After merging",
        "To edit by hand",
    ]
    assert browser.js("document.querySelector('#main .quote').textContent") == (
        "\u201cMarketing hands out codes at events and wants them to work the same day.\u201d"
    )
    source = browser.js("document.querySelector('#main .source').textContent")
    assert source.startswith("Source: commit ") and source.endswith(": Add coupon codes to checkout")
    assert browser.js("document.querySelector('#main .run').firstChild.textContent") == "Then run"
    assert browser.js(TEXTS.format("#main .run a")) == ["tests/test_coupons.py", "tests/test_pricing.py"]


def test_a_file_and_line_opens_in_the_editor_the_settings_name(
    browser: Browser, tmp_path: Path, _explain_home: Path
) -> None:
    """A comment is the source here, so the reason's own link is one of them."""
    settings(_explain_home, '[map]\neditor_url = "cursor://file/{path}:{line}"\n')
    repo = shown(browser, tmp_path, "comment")
    root = "cursor://file/" + quote(str(repo.resolve()))
    assert browser.js(HREF.format("shop/coupons.py:6")) == f"{root}/shop/coupons.py:6"  # an edit point
    assert browser.js(HREF.format("comment at shop/coupons.py:5")) == f"{root}/shop/coupons.py:5"
    assert browser.js(HREF.format("tests/test_coupons.py")) == f"{root}/tests/test_coupons.py:1"
    outside = "[...document.querySelectorAll('#main a')].filter(a => !a.href.startsWith({0!r})).length"
    assert browser.js(outside.format(root + "/")) == 0


def test_choosing_an_area_shows_it_and_a_reason_nobody_wrote_down_is_called_a_guess(
    browser: Browser, tmp_path: Path
) -> None:
    shown(browser, tmp_path)
    pick(browser, REST_AREA)
    assert browser.js("document.querySelector('#main .guess').textContent") == (
        "A guess: no commit message, comment or document gives the reason."
    )
    assert browser.js("location.hash") == "#a2"


def test_the_files_not_read_are_listed_with_the_reason(browser: Browser, tmp_path: Path) -> None:
    shown(browser, tmp_path)
    pick(browser, "Files not read")
    assert browser.js(TEXTS.format("#main .filelist li a")) == [".env"]
    assert browser.js(TEXTS.format("#main .filelist li span")) == [
        "looks like a secret (keys, credentials, .env); never indexed or sent"
    ]


def test_the_map_asks_no_questions(browser: Browser, tmp_path: Path) -> None:
    shown(browser, tmp_path)
    assert browser.js(f"{ASKING}.length") == 0
    pick(browser, REST_AREA)
    assert browser.js(f"{ASKING}.length") == 0


def test_an_area_the_run_did_not_finish_is_named_on_the_page(
    browser: Browser, tmp_path: Path, _explain_home: Path
) -> None:
    repo, _, _ = stopped(tmp_path, _explain_home)
    browser.open((page_folder(repo) / "index.html").as_uri(), ready=READY)
    assert browser.js(TEXTS.format("#areas .badge")) == ["unfinished"]
    pick(browser, REST_AREA)
    assert browser.js("document.querySelector('#main .unfinished').textContent") == (
        "Unfinished: the run stopped at its cost limit before this area was written. "
        "Run the same command again to continue; finished areas are cached."
    )
    assert browser.js(TEXTS.format("#main .row h3")) == ["Blast radius", "After merging", "To edit by hand"]
