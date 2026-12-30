"""Line comments from the change map. Intent: "From an area, Comment
in Plannotator opens plannotator review on the same change, so line comments return to the session"; "hide
the button when Plannotator is missing". And "other pages in the browser
cannot start a run"."""

import json
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from explain_this.adapters.git import EMPTY_TREE
from explain_this.comments import Inbox
from explain_this.desk import LessonDesk
from explain_this.paths import project_id
from explain_this.server import make_server
from tests.area_fakes import CHECKOUT_FILES, PRICING_FILES, page_data, page_folder, two_areas
from tests.cdp import CHROME, Browser
from tests.plannotator_fake import DISMISSED, LINK, Plannotator
from tests.test_desk import OTHER_PAGES, Model, Shop
from tests.test_map_lesson_page import READY
from tests.test_older_maps import make_older
from tests.test_plugin import running

COMMENT = "/api/comments/start"
SAYS = "document.getElementById('reviewsays').textContent"
OFFERS = "document.getElementById('review').textContent"
ONE = {"map": "shop", "area": "a1"}
FEEDBACK = "# Code Review Feedback\n\n## shop/pricing.py\n\n### Line 8 (new)\nSay the cap in the message.\n"
NO_PLANNOTATOR = "/usr/bin:/bin"  # where git is, and Plannotator never


@pytest.fixture
def plannotator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Plannotator:
    return Plannotator(tmp_path, monkeypatch)


@pytest.fixture
def served(tmp_path: Path) -> Iterator[Callable[..., Shop]]:
    """Draws the fixture's change, `before` having run on the repository, and serves its map."""
    ends: list[Callable[[], None]] = []

    def serve(before: Callable[[Path], None] = lambda _: None) -> Shop:
        repo, conn = two_areas(tmp_path, before)
        model = Model(conn)
        desk = LessonDesk(repo, asker=lambda: model, out=lambda _: None)
        srv = make_server(page_folder(repo).parent, project_id(repo), port=0, desk=desk)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        ends.extend((srv.shutdown, srv.server_close, desk.close))
        return Shop(repo, model, desk, srv.server_port)

    yield serve
    for end in ends:
        end()


def review(shop: Shop, state: str) -> dict[str, Any]:
    """What the page is told of the review, once its state is `state`."""
    end = time.monotonic() + 20
    while (now := shop.state()["review"])["state"] != state:
        assert time.monotonic() < end, now
        time.sleep(0.05)
    return now


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def uncommitted(repo: Path) -> None:
    git(repo, "reset", "--mixed", "HEAD~1")


def commit_more(repo: Path) -> None:
    (repo / "later.txt").write_text("not part of the change\n")
    git(repo, "add", "later.txt")
    git(repo, "commit", "-m", "later work")


def nothing(repo: Path) -> None:
    del repo


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (nothing, nothing),
        (uncommitted, nothing),
        (nothing, commit_more),
        (nothing, uncommitted),
        (nothing, make_older),
    ],
    ids=[
        "the last commit",
        "uncommitted, new files too",
        "commits came after it",
        "its commit was undone",
        "an older version drew it",
    ],
)
def test_plannotator_shows_the_very_change_on_the_map(
    served: Callable[..., Shop],
    plannotator: Plannotator,
    before: Callable[[Path], None],
    after: Callable[[Path], None],
) -> None:
    shop = served(before)
    after(shop.repo)
    assert shop.send("POST", COMMENT, ONE) == (200, {})
    assert plannotator.shows() == sorted(CHECKOUT_FILES + PRICING_FILES)
    assert review(shop, "open")["url"] == LINK


def test_the_first_commit_of_a_repository_can_be_commented_on(
    served: Callable[..., Shop], plannotator: Plannotator
) -> None:
    """It has no commit before it that Plannotator could compare with. The map is the fixture's, told that
    it is of the repository's first commit, which is checked out."""
    shop = served()
    git(shop.repo, "checkout", "HEAD~1")
    first = git(shop.repo, "rev-parse", "HEAD").strip()
    kept = page_folder(shop.repo) / "work" / "map.json"
    kept.write_text(json.dumps(page_data(shop.repo) | {"rev_range": f"{EMPTY_TREE}..{first}"}))
    assert shop.send("POST", COMMENT, ONE) == (200, {})
    assert plannotator.shows() == [
        "old_notes.py",
        "shop/__init__.py",
        "shop/api.py",
        "shop/checkout.py",
        "shop/models.py",
        "tests/test_models.py",
    ]


def test_comments_return_to_the_session_that_waits_for_them_and_to_it_alone(
    served: Callable[..., Shop], plannotator: Plannotator
) -> None:
    shop = served()
    with running(shop.repo, "comments") as session:
        shop.send("POST", COMMENT, ONE)
        review(shop, "open")
        plannotator.send(FEEDBACK)
        told, _ = session.communicate(timeout=20)
    assert session.returncode == 0 and FEEDBACK in told
    assert "The review was opened from the area Capped discounts." in told
    assert review(shop, "sent")["unread"] is False
    assert Inbox(shop.repo).take() == []


def test_comments_nobody_waits_for_are_kept_and_an_approval_is_passed_on_too(
    served: Callable[..., Shop], plannotator: Plannotator
) -> None:
    shop = served()
    approved = "# Code Review\n\nCode review completed — no changes requested."
    for outcome in (
        {"decision": "annotated", "message": FEEDBACK},
        {"decision": "approved", "message": approved},
    ):
        shop.send("POST", COMMENT, ONE)
        review(shop, "open")
        plannotator.end(outcome)
        assert review(shop, "sent")["unread"] is True
    with running(shop.repo, "comments") as session:
        told, _ = session.communicate(timeout=20)
    assert 0 < told.index(FEEDBACK) < told.index(approved)


def test_closing_plannotator_without_comments_tells_the_session_nothing(
    served: Callable[..., Shop], plannotator: Plannotator
) -> None:
    shop = served()
    shop.send("POST", COMMENT, ONE)
    plannotator.end(DISMISSED)
    review(shop, "closed")
    assert Inbox(shop.repo).take() == []


def test_the_page_says_why_when_plannotator_stops(
    served: Callable[..., Shop], plannotator: Plannotator
) -> None:
    shop = served()
    plannotator.refuse("Base ref not found: deadbeef", "Pass a branch, remote branch, tag, or commit.")
    shop.send("POST", COMMENT, ONE)
    assert review(shop, "failed")["message"] == "Base ref not found: deadbeef"


def test_one_review_is_open_at_a_time(served: Callable[..., Shop], plannotator: Plannotator) -> None:
    shop = served()
    shop.send("POST", COMMENT, ONE)
    status, reply = shop.send("POST", COMMENT, {"map": "shop", "area": "a2"})
    assert status == 409 and reply["error"].startswith("A review is already open in Plannotator.")
    plannotator.end(DISMISSED)
    review(shop, "closed")
    assert shop.send("POST", COMMENT, {"map": "shop", "area": "a2"}) == (200, {})


def test_a_map_of_uncommitted_changes_since_committed_opens_no_other_change(
    served: Callable[..., Shop], plannotator: Plannotator
) -> None:
    """New work may be uncommitted by then, and it is not what the map shows."""
    del plannotator
    shop = served(uncommitted)
    git(shop.repo, "add", "--all")
    git(shop.repo, "commit", "-m", "the change")
    (shop.repo / "later.txt").write_text("the next change\n")
    status, reply = shop.send("POST", COMMENT, ONE)
    assert status == 409 and "were committed or undone since it was drawn" in reply["error"]
    assert shop.state()["review"] == {"state": "none"}


@pytest.mark.parametrize("headers", OTHER_PAGES.values(), ids=OTHER_PAGES.keys())
def test_another_page_cannot_open_a_review(
    served: Callable[..., Shop], plannotator: Plannotator, headers: dict[str, str | None]
) -> None:
    del plannotator
    shop = served()
    assert shop.send("POST", COMMENT, ONE, **headers)[0] == 403
    assert shop.state()["review"] == {"state": "none"}


# -- the button, in a browser ---------------------------------------------------------------------------
in_a_browser = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome not installed")


def open_map(browser: Browser, shop: Shop) -> None:
    browser.open(f"http://127.0.0.1:{shop.port}/shop/index.html", ready=READY)
    browser.wait_for("document.querySelector('#lesson button')")  # the server has answered


@in_a_browser
def test_the_button_opens_the_review_and_the_page_follows_it(
    served: Callable[..., Shop], plannotator: Plannotator, browser: Browser
) -> None:
    shop = served()
    open_map(browser, shop)
    assert browser.js(OFFERS) == "Comment in Plannotator" and browser.js(SAYS) == ""
    browser.js("document.querySelector('#review button').click()")
    browser.wait_for(f"{OFFERS} === 'Go to Plannotator'")
    assert browser.js("document.querySelector('#review a').href") == f"{LINK}/"
    browser.js("location.hash = '#a2'")
    browser.wait_for("document.querySelector('#main h2').textContent === 'Discounts at checkout'")
    assert browser.js(OFFERS) == "Go to Plannotator"
    plannotator.send(FEEDBACK)
    browser.wait_for(f"{SAYS}.includes('explain-this comments')")
    assert browser.js(OFFERS) == "Comment in Plannotator"
    Inbox(shop.repo).take()
    browser.wait_for(f"{SAYS} === 'Your comments were delivered.'")
    assert not [m for m in browser.console if "Content Security Policy" in m]


@in_a_browser
def test_a_review_turned_down_says_why_under_the_button(
    served: Callable[..., Shop], plannotator: Plannotator, browser: Browser
) -> None:
    del plannotator
    shop = served(uncommitted)
    open_map(browser, shop)
    git(shop.repo, "stash", "--include-untracked")
    browser.js("document.querySelector('#review button').click()")
    browser.wait_for(f"{SAYS}.includes('Draw the map again to comment on the change as it stands.')")
    assert browser.js(OFFERS) == "Comment in Plannotator"


@in_a_browser
def test_without_plannotator_there_is_no_button(
    served: Callable[..., Shop], browser: Browser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", NO_PLANNOTATOR)
    shop = served()
    open_map(browser, shop)
    assert browser.js(OFFERS) == ""
    assert shop.send("POST", COMMENT, ONE) == (409, {"error": "Plannotator is no longer installed."})


@in_a_browser
def test_a_map_opened_from_disk_has_no_button(
    tmp_path: Path, plannotator: Plannotator, browser: Browser
) -> None:
    """No server is there to open Plannotator."""
    del plannotator
    repo, _ = two_areas(tmp_path)
    browser.open((page_folder(repo) / "index.html").as_uri(), ready=READY)
    browser.wait_for("document.getElementById('lesson').textContent.includes('explain-this run')")
    assert browser.js(OFFERS) == ""
