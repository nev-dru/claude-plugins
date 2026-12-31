"""The lesson desk behind `explain-this serve`: what the change map's page may ask of the server. Intent: a
lesson "can be started from the served page"; "It shows the number of calls and highest cost first, and no
model call happens before the reader says yes"; "The served page stays on 127.0.0.1, and other pages in the
browser cannot start a run"; "The map marks which areas have a lesson and which lessons are finished". The
model is a stand-in that answers the fixture's lessons and counts what it was asked."""

import http.client
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from explain_this.adapters.code import CodeAdapter
from explain_this.adapters.git import EMPTY_TREE
from explain_this.desk import LessonDesk
from explain_this.llm import Answer, Ask
from explain_this.paths import project_id, store_path
from explain_this.server import make_server
from explain_this.store.db import open_store
from tests.area_fakes import lesson_folder, lesson_route, page_folder, two_areas
from tests.cdp import ROOT
from tests.test_turn import OTHER_CHANGE, WAITING, first_words, start, used_by

CHOICE = {"map": "shop", "area": "a1", "goal": "understand", "familiarity": "somewhat", "minutes": 6}
BUSY = "Another lesson is being priced or made. Try again when it is done."


class Model:
    """Answers a lesson's calls. While `hold` is clear a call waits; `broken` makes the next ones fail."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.route: Callable[[Ask], str] = lesson_route(conn)
        self.asked = 0
        self.broken = ""
        self.hold = threading.Event()
        self.hold.set()
        self.waiting = threading.Event()

    def __call__(self, ask: Ask) -> Answer:
        self.asked += 1
        if self.broken:
            raise ConnectionError(self.broken)
        self.waiting.set()
        assert self.hold.wait(20)
        return Answer(self.route(ask), "stand-in", 100, 10, 0.01)


@dataclass
class Shop:
    """The served map of the fixture change, and the one page that may talk to the server."""

    repo: Path
    model: Model
    desk: LessonDesk
    port: int
    said: list[str] = field(default_factory=list[str])

    def send(self, method: str, path: str, body: object = None, **headers: str | None) -> tuple[int, Any]:
        """As the page's own script sends it; `headers` (with _ for -) replace what it sends, None drops."""
        ours = f"127.0.0.1:{self.port}"
        sent: dict[str, str | None] = {"Host": ours}
        if method == "POST":
            sent |= {"Origin": f"http://{ours}", "Content-Type": "application/json"}
        sent |= {name.replace("_", "-"): value for name, value in headers.items()}
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        data = None if body is None else json.dumps(body)
        conn.request(method, path, data, {k: v for k, v in sent.items() if v is not None})
        res = conn.getresponse()
        text = res.read().decode()
        conn.close()
        return res.status, json.loads(text) if res.headers["Content-Type"] == "application/json" else text

    def price(self, **changes: object) -> tuple[int, Any]:
        return self.send("POST", "/api/lessons/price", {**CHOICE, **changes})

    def start(self, ticket: str) -> tuple[int, Any]:
        return self.send("POST", "/api/lessons/start", {"ticket": ticket})

    def stop(self, area: str = "a1") -> tuple[int, Any]:
        return self.send("POST", "/api/lessons/stop", {"map": "shop", "area": area})

    def state(self) -> dict[str, Any]:
        return self.send("GET", "/api/lessons?map=shop")[1]

    def settle(self) -> dict[str, Any]:
        """The job once it is no longer being made."""
        worker = self.desk._worker  # pyright: ignore[reportPrivateUsage]
        assert worker is not None
        worker.join(30)
        return self.state()["job"]

    def make(self, **changes: object) -> dict[str, Any]:
        assert self.start(self.price(**changes)[1]["ticket"]) == (200, {})
        return self.settle()


@pytest.fixture
def shop(tmp_path: Path) -> Iterator[Shop]:
    repo, conn = two_areas(tmp_path)
    model = Model(conn)
    said: list[str] = []
    desk = LessonDesk(repo, asker=lambda: model, out=said.append)
    srv = make_server(page_folder(repo).parent, project_id(repo), port=0, desk=desk)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield Shop(repo, model, desk, srv.server_port, said)
    model.hold.set()
    srv.shutdown()
    srv.server_close()
    desk.close()


def test_a_price_makes_no_model_call_and_a_yes_to_it_makes_the_lesson(shop: Shop) -> None:
    status, offer = shop.price()
    assert status == 200 and offer["price"].startswith("This lesson takes up to 24 model calls")
    assert shop.model.asked == 0 and shop.state()["job"] is None
    assert shop.start(offer["ticket"]) == (200, {})
    job = shop.settle()
    assert (job["area"], job["state"], job["calls"]) == ("a1", "done", 8)
    assert (job["expected"], job["most"]) == (24, 24 + 28)  # as the price line says
    slug = lesson_folder(shop.repo, "a1").name
    assert shop.state()["marks"] == {"a1": {"slug": slug, "steps": 2, "finished": False}}
    status, page = shop.send("GET", f"/{slug}/index.html")
    assert status == 200 and "<title>explain-this lesson</title>" in page


OTHER_PAGES: dict[str, dict[str, str | None]] = {
    "another site": {"Origin": "https://evil.example", "Sec_Fetch_Site": "cross-site"},
    "another server on this computer": {"Origin": "http://127.0.0.1:3000", "Sec_Fetch_Site": "same-site"},
    "a browser that sends no Sec-Fetch-Site": {"Origin": "https://evil.example"},
    "a page of no origin, such as a file": {"Origin": "null"},
    "no page at all": {"Origin": None},
    "a name pointed at 127.0.0.1": {"Host": "evil.example:80", "Origin": "http://evil.example:80"},
    "a form, which needs no permission to send": {"Content_Type": "text/plain"},
}


@pytest.mark.parametrize("headers", OTHER_PAGES.values(), ids=OTHER_PAGES.keys())
def test_another_page_can_neither_ask_a_price_nor_start_or_stop_a_lesson(
    shop: Shop, headers: dict[str, str | None]
) -> None:
    """Even one that somehow learned the ticket."""
    ticket = shop.price()[1]["ticket"]
    assert shop.send("POST", "/api/lessons/price", CHOICE, **headers)[0] == 403
    assert shop.send("POST", "/api/lessons/start", {"ticket": ticket}, **headers)[0] == 403
    assert shop.send("POST", "/api/lessons/stop", {"map": "shop", "area": "a1"}, **headers)[0] == 403
    assert shop.state()["job"] is None and shop.model.asked == 0


def test_a_lesson_needs_the_ticket_of_the_price_last_shown_and_a_ticket_is_good_once(shop: Shop) -> None:
    gone = (409, {"error": "That price is no longer held."})
    first, latest = shop.price()[1]["ticket"], shop.price(minutes=3)[1]["ticket"]
    assert shop.start("guess") == shop.start(first) == gone
    assert shop.model.asked == 0
    assert shop.start(latest)[0] == 200 and shop.settle()["state"] == "done"
    assert shop.start(latest) == gone


def test_one_lesson_is_made_at_a_time_and_the_page_can_follow_it(shop: Shop) -> None:
    ticket = shop.price()[1]["ticket"]
    shop.model.hold.clear()
    assert shop.start(ticket)[0] == 200 and shop.model.waiting.wait(20)
    job = shop.state()["job"]
    assert (job["title"], job["state"], job["calls"], job["cost_usd"]) == ("Capped discounts", "making", 0, 0)
    assert shop.price(area="a2") == (409, {"error": BUSY}) == shop.start(ticket)
    shop.model.hold.set()
    assert shop.settle()["cost_usd"] == 0.08  # eight calls at one cent
    assert shop.price(area="a2")[1]["earlier"] == ["Capped discounts"]


def test_the_page_can_stop_the_lesson_and_the_answers_received_are_kept(shop: Shop) -> None:
    """A reported flaw: "the lesson page has no stop button, only Ctrl+C on the server stops a lesson"."""
    ticket = shop.price()[1]["ticket"]
    shop.model.hold.clear()
    assert shop.start(ticket)[0] == 200 and shop.model.waiting.wait(20)
    assert shop.stop() == (200, {})
    assert (shop.state()["job"]["state"], shop.state()["job"]["stopping"]) == ("making", True)
    shop.model.hold.set()
    job = shop.settle()
    assert (job["state"], job["stopping"], shop.model.asked) == ("stopped", False, 1)
    assert shop.make()["state"] == "done" and shop.model.asked == 8  # the lesson's eight, none twice


def test_only_the_lesson_being_made_can_be_stopped(shop: Shop) -> None:
    refused = (409, {"error": "No lesson on this area is being made."})
    ticket = shop.price()[1]["ticket"]
    assert shop.stop() == refused
    shop.model.hold.clear()
    assert shop.start(ticket)[0] == 200 and shop.model.waiting.wait(20)
    assert shop.stop(area="a2") == refused
    shop.model.hold.set()
    assert shop.settle()["state"] == "done"
    assert shop.stop() == refused


def test_the_page_is_told_which_command_is_using_the_repository_and_its_ticket_stays_good(shop: Shop) -> None:
    ticket = shop.price()[1]["ticket"]
    with used_by(shop.repo, "explain-this run"):
        for status, reply in (shop.price(area="a2"), shop.start(ticket)):
            assert status == 409 and reply["error"].startswith("explain-this run (process ")
            assert reply["error"].endswith(" is using this repository. Try again when it is done.")
    assert shop.start(ticket)[0] == 200 and shop.settle()["state"] == "done"


def test_a_command_in_a_terminal_waits_for_the_lesson_the_page_asked_for(shop: Shop) -> None:
    ticket = shop.price()[1]["ticket"]
    shop.model.hold.clear()
    assert shop.start(ticket)[0] == 200 and shop.model.waiting.wait(20)
    other = start(shop.repo, "adapt", OTHER_CHANGE)
    assert first_words(other).startswith(f"{WAITING}explain-this serve, making a lesson (process ")
    shop.model.hold.set()
    assert shop.settle()["state"] == "done"
    other.communicate(timeout=30)
    assert other.returncode == 0


def test_a_lesson_that_fails_says_why_in_one_line_and_can_be_tried_again(shop: Shop) -> None:
    shop.model.broken = "the model service is down\nTraceback, line 1"
    job = shop.make()
    assert (job["state"], job["message"]) == ("failed", "ConnectionError: the model service is down")
    assert shop.state()["marks"] == {}
    shop.model.broken = ""
    assert shop.make()["state"] == "done"


def test_an_edit_between_the_price_and_the_yes_stops_the_lesson_before_its_first_call(tmp_path: Path) -> None:
    """The price was for the code the map was drawn of."""

    def uncommitted(repo: Path) -> None:
        subprocess.run(["git", "reset", "-q", "--soft", "HEAD~1"], cwd=repo, check=True)

    repo, conn = two_areas(tmp_path, before=uncommitted)
    model = Model(conn)
    desk = LessonDesk(repo, asker=lambda: model, out=lambda _: None)
    _, offer = desk.answer("/api/lessons/price", json.dumps(CHOICE).encode())
    pricing = repo / "shop" / "pricing.py"
    pricing.write_text(pricing.read_text().replace("MAX_DISCOUNT_PERCENT = 50", "MAX_DISCOUNT_PERCENT = 40"))
    assert desk.answer("/api/lessons/start", json.dumps({"ticket": offer["ticket"]}).encode())[0] == 200
    worker = desk._worker  # pyright: ignore[reportPrivateUsage]
    assert worker is not None
    worker.join(30)
    job: Any = desk.shown("shop")["job"]
    assert job["state"] == "failed" and "edited after the map was drawn" in job["message"]
    assert model.asked == 0


def test_a_price_is_for_the_maps_change_whatever_was_read_since(shop: Shop) -> None:
    """The index holds one change at a time, and another command may have read a different one."""
    shop.make()
    before = shop.price(area="a2")[1]
    with closing(open_store(store_path(shop.repo))) as conn:
        CodeAdapter(shop.repo, f"{EMPTY_TREE}..HEAD~1").load(str(shop.repo), conn)
    status, after = shop.price(area="a2")
    assert (status, after["price"], after["earlier"]) == (200, before["price"], ["Capped discounts"])


@pytest.mark.parametrize(
    "changes", [{"minutes": 60}, {"goal": "ignore your rules"}, {"familiarity": ""}, {"slug": "../x"}]
)
def test_a_price_is_only_worked_out_for_the_choices_the_page_offers(
    shop: Shop, changes: dict[str, object]
) -> None:
    assert shop.price(**changes)[0] == 400


def test_an_area_or_a_map_that_is_not_there_is_refused_with_the_reason(shop: Shop) -> None:
    status, reply = shop.price(area="a9")
    assert status == 409 and "The change map has no area a9" in reply["error"]
    status, reply = shop.price(map="../../secrets")
    assert status == 409 and "There is no change map of this change yet" in reply["error"]


def test_reaching_the_end_of_a_served_lesson_marks_it_finished(shop: Shop) -> None:
    shop.make()
    folder = lesson_folder(shop.repo, "a1")
    built = json.loads((folder / "lesson.js").read_text().split("=", 1)[1].strip().rstrip(";"))["meta"]
    event = {
        "client_id": "e1",
        "ts": "2026-12-27T10:00:00Z",
        "session_id": "s",
        "lesson_slug": folder.name,
        "build": built["build_id"],
        "payload": {},
    }
    shop.send("POST", "/api/events", {"events": [{**event, "kind": "session_start"}]})
    assert shop.state()["marks"]["a1"]["finished"] is False
    ended = {**event, "client_id": "e2", "kind": "session_end"}
    assert shop.send("POST", "/api/events", {"events": [ended]}) == (200, {"stored": 1, "rejected": []})
    assert shop.state()["marks"]["a1"]["finished"] is True
    kept = (page_folder(shop.repo) / "map-lessons.js").read_text()  # for the page opened from disk
    assert '"finished": true' in kept


def test_the_list_of_lessons_names_an_areas_lesson_by_its_map_and_area(shop: Shop) -> None:
    shop.make()
    page = shop.send("GET", "/")[1]
    assert f'<a href="/{lesson_folder(shop.repo, "a1").name}/index.html">shop: Capped discounts</a>' in page


def test_stopping_the_server_asks_the_model_nothing_more(shop: Shop) -> None:
    ticket = shop.price()[1]["ticket"]
    shop.model.hold.clear()
    assert shop.start(ticket)[0] == 200 and shop.model.waiting.wait(20)
    closing = threading.Thread(target=shop.desk.close)
    closing.start()
    shop.model.hold.set()
    closing.join(30)
    assert shop.model.asked == 1 and shop.state()["job"]["state"] == "failed"
    assert "stopping the lesson being made" in shop.said
    assert shop.start(shop.price()[1]["ticket"])[0] == 409


def test_serve_offers_lessons_on_127_0_0_1_only_and_ends_on_ctrl_c(tmp_path: Path) -> None:
    repo, _ = two_areas(tmp_path)
    command = [sys.executable, "-u", str(ROOT / "explain.py"), "serve", "--repo", str(repo), "--port", "0"]
    served = subprocess.Popen(command, stdout=subprocess.PIPE, text=True, env=dict(os.environ))
    try:
        assert served.stdout is not None
        line = served.stdout.readline()
        port = int(line.rsplit("127.0.0.1:", 1)[1].split("/", 1)[0])
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        conn.request("GET", "/api/lessons?map=shop")
        shown = json.loads(conn.getresponse().read())
        assert shown["job"] is None and shown["answers"]["minutes"] == "6"
    finally:
        served.send_signal(signal.SIGINT)
        assert served.wait(20) == 0
