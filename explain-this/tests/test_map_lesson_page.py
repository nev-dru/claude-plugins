"""Asking for a lesson on the change map's page, in a browser. Intent: "Each
area of the change map opens a lesson about that area only, made when the reader asks for it"; "It shows the
number of calls and highest cost first, and no model call happens before the reader says yes"; "The map marks
which areas have a lesson and which lessons are finished"; "other pages in the browser cannot start a run".
What the server itself refuses is tested in test_desk.py."""

import json
import threading
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from explain_this.desk import LessonDesk
from explain_this.paths import project_id
from explain_this.server import make_server
from tests.area_fakes import learn, lesson_folder, page_folder, two_areas
from tests.cdp import CHROME, Browser, click
from tests.test_desk import Model

pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome not installed")

READY = "!!document.querySelector('#main h2')"
LESSON = "document.getElementById('lesson')"
SAYS = "document.getElementById('lesson').textContent.includes({0!r})"
CAN_PRESS = (
    "[...document.querySelectorAll('#lesson button, #lesson a')]"
    ".filter(n => !n.disabled).map(n => n.textContent)"
)
BADGES = (
    "[...document.querySelectorAll('#areas li')]"
    ".map(n => (n.querySelector('.badge') || {}).textContent || '')"
)
THREE_STEPS = (
    "(s => { s.value = '3'; s.dispatchEvent(new Event('change')); })"
    "(document.querySelector('#lesson select'))"
)
BACK = "document.querySelector('#lessonpane a[href*=\"#a1\"]')"


def press(browser: Browser, text: str) -> None:
    """Press the button once the lesson's part of the page offers it."""
    browser.wait_for(f"{CAN_PRESS}.includes({text!r})")
    click(browser, text)


class Quiet(SimpleHTTPRequestHandler):
    """An ordinary web server's pages, with none of our headers."""

    def log_message(self, format: str, *args: object) -> None:
        del format, args


class Page:
    """The served map of the fixture change, open in the browser."""

    def __init__(
        self, browser: Browser, repo: Path, model: Model, desk: LessonDesk, served: ThreadingHTTPServer
    ) -> None:
        self.browser, self.repo, self.model, self.desk = browser, repo, model, desk
        self.home = f"http://127.0.0.1:{served.server_port}"
        self.open()

    def open(self) -> None:
        self.browser.open(f"{self.home}/shop/index.html", ready=READY)
        self.browser.wait_for(f"{CAN_PRESS}.length")

    def pick(self, area: str) -> None:
        self.browser.js(f"location.hash = {'#' + area!r}")
        self.browser.wait_for(f"document.querySelector('#areas a[aria-current]').hash === {'#' + area!r}")

    def press(self, text: str) -> None:
        press(self.browser, text)

    def make(self) -> None:
        self.press("Make a lesson")
        self.press("Make this lesson")
        self.browser.wait_for(f"{CAN_PRESS}.includes('Open the lesson')")


@pytest.fixture
def page(tmp_path: Path, browser: Browser) -> Iterator[Page]:
    repo, conn = two_areas(tmp_path)
    model = Model(conn)
    desk = LessonDesk(repo, asker=lambda: model, out=lambda _: None)
    served = make_server(page_folder(repo).parent, project_id(repo), port=0, desk=desk)
    threading.Thread(target=served.serve_forever, daemon=True).start()
    yield Page(browser, repo, model, desk, served)
    model.hold.set()
    served.shutdown()
    served.server_close()
    desk.close()


def test_the_price_comes_first_and_only_a_yes_makes_the_lesson(page: Page) -> None:
    b = page.browser
    assert b.js(CAN_PRESS) == ["Make a lesson"]
    page.press("Make a lesson")
    b.wait_for(SAYS.format("This lesson takes up to 24 model calls"))
    b.js(THREE_STEPS)
    b.wait_for(SAYS.format("This lesson takes up to 15 model calls"))
    page.press("Not now")
    assert b.js(CAN_PRESS) == ["Make a lesson"] and page.model.asked == 0
    page.model.hold.clear()
    page.press("Make a lesson")
    page.press("Make this lesson")
    b.wait_for(SAYS.format("Making the lesson: 0 of up to 15 model calls made, $0.00 so far"))
    page.pick("a2")
    b.wait_for(SAYS.format("A lesson on Capped discounts is being made."))
    assert b.js(CAN_PRESS) == []
    page.pick("a1")
    page.model.hold.set()
    b.wait_for(f"{CAN_PRESS}.includes('Open the lesson')")
    assert not [m for m in b.console if "Content Security Policy" in m]


def test_a_lesson_being_made_can_be_stopped_from_its_area_and_made_later(page: Page) -> None:
    """A reported flaw: "the lesson page has no stop button, only Ctrl+C on the server stops a lesson"."""
    b = page.browser
    page.model.hold.clear()
    page.press("Make a lesson")
    page.press("Make this lesson")
    b.wait_for(f"{CAN_PRESS}.length === 1 && {CAN_PRESS}[0] === 'Stop the lesson'")
    page.press("Stop the lesson")
    b.wait_for(SAYS.format("Stopping the lesson."))
    assert b.js(CAN_PRESS) == []
    page.model.hold.set()
    b.wait_for(SAYS.format("You stopped the lesson."))
    assert b.js(CAN_PRESS) == ["Make a lesson"]
    page.make()


def test_the_list_marks_a_lesson_made_and_then_finished(page: Page) -> None:
    b = page.browser
    assert b.js(BADGES) == ["", ""]
    page.make()
    assert b.js(BADGES) == ["lesson", ""]
    b.js(f"{LESSON}.querySelector('a').click()")
    b.wait_for("!!window.ExplainPlayer")
    b.js("ExplainPlayer.go('summary')")
    assert b.js(f"{BACK}.textContent") == "Back to the change map"
    b.js(f"{BACK}.click()")
    b.wait_for(f"{READY} && {BADGES}[0] === 'lesson finished'")
    assert b.js("location.hash") == "#a1"


def test_a_lesson_names_its_area_and_links_to_the_lessons_it_builds_on(page: Page) -> None:
    b = page.browser
    page.make()
    page.pick("a2")
    page.press("Make a lesson")
    b.wait_for(SAYS.format("It may build on your lesson on Capped discounts."))
    page.press("Make this lesson")
    b.wait_for(f"{CAN_PRESS}.includes('Open the lesson')")
    b.js(f"{LESSON}.querySelector('a').click()")
    b.wait_for("!!window.ExplainPlayer")
    intro = b.js("document.getElementById('lessonpane').textContent")
    assert "This lesson is on one area of the change: Discounts at checkout." in intro
    assert "It builds on Discount rule from your lesson on Capped discounts." in intro
    links = b.js("[...document.querySelectorAll('#lessonpane a')].map(a => a.href)")
    earlier = lesson_folder(page.repo, "a1").name
    assert links == [f"{page.home}/shop/index.html#a2", f"{page.home}/{earlier}/index.html"]
    b.js("ExplainPlayer.go('step', 1)")
    click(b, "Glossary (g)")
    meanings = b.js("document.querySelector('.glossary').textContent")
    assert "(Taught in your lesson on Capped discounts)" in meanings


def test_a_failed_lesson_says_why_and_offers_the_price_again(page: Page) -> None:
    page.model.broken = "the model service is down"
    page.press("Make a lesson")
    page.press("Make this lesson")
    page.browser.wait_for(SAYS.format("No lesson was made. ConnectionError: the model service is down"))
    page.model.broken = ""
    page.make()


def test_a_page_of_another_server_cannot_start_a_lesson(page: Page, tmp_path: Path) -> None:
    """Even one that learned the ticket of a price, in both ways a script can send it: as JSON, for which the
    browser asks the server first, and as text, which does arrive."""
    choice = {"map": "shop", "area": "a1", "goal": "plan", "familiarity": "new", "minutes": 3}
    _, offer = page.desk.answer("/api/lessons/price", json.dumps(choice).encode())
    body = json.dumps({"ticket": offer["ticket"]})
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    (folder / "index.html").write_text("<!doctype html><title>Another page</title><h1>Another page</h1>")
    other = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(folder)))
    threading.Thread(target=other.serve_forever, daemon=True).start()
    b = page.browser
    b.open(f"http://127.0.0.1:{other.server_port}/", ready="!!document.querySelector('h1')")
    for options in ("headers: {'Content-Type': 'application/json'}", "mode: 'no-cors'"):
        post = f"fetch('{page.home}/api/lessons/start', {{method: 'POST', body: {body!r}, {options}}})"
        assert b.js(f"{post}.then(() => 'answered', () => 'no answer')") == "no answer"
    look = f"fetch('{page.home}/api/lessons?map=shop')"
    assert b.js(f"{look}.then(() => 'answered', () => 'no answer')") == "no answer"
    other.shutdown()
    other.server_close()
    assert page.desk.shown("shop")["job"] is None and page.model.asked == 0


def test_from_disk_a_made_lesson_opens_and_the_command_for_another_is_shown(
    tmp_path: Path, browser: Browser
) -> None:
    """The page cannot ask for one there: nothing serves it."""
    repo, conn = two_areas(tmp_path)
    learn(repo, conn, "a1", "--yes")
    browser.open((page_folder(repo) / "index.html").as_uri(), ready=READY)
    assert browser.js(CAN_PRESS) == ["Open the lesson"] and browser.js(BADGES) == ["lesson", ""]
    assert (
        browser.js(f"{LESSON}.querySelector('a').href") == (lesson_folder(repo, "a1") / "index.html").as_uri()
    )
    browser.js("location.hash = '#a2'")
    browser.wait_for(SAYS.format("explain-this run --map-slug shop --area a2"))
    assert browser.js(CAN_PRESS) == []
