"""What the served change map's page can ask for: a lesson, or a review in Plannotator (comments.py). For a
lesson it gets a price first, which makes no model call, and then says yes to that very price by its ticket.
It may also stop the lesson being made.
One lesson is made at a time, and none while a command in a terminal has the project's index: pricing and
making both read the change into it."""

import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal, TextIO

from pydantic import AfterValidator, BaseModel, ConfigDict, ValidationError

from explain_this.arealesson import Answers, AreaError, AreaLesson, make_lesson, prepare_lesson
from explain_this.build_lesson import BuildRefusedError
from explain_this.changemap.lessons import Shelf
from explain_this.changemap.older import OlderMapError
from explain_this.claude import ClaudeAsker, ClaudeError
from explain_this.comments import COMMENT, ReviewDesk, ReviewError, Wanted
from explain_this.config import Config, ConfigError, load_config
from explain_this.engine import RunStopped
from explain_this.llm import Asker, Caller, ModelError
from explain_this.paths import store_path
from explain_this.pipeline.intake import FAMILIARITY, GOALS, usual_answers
from explain_this.pipeline.run import NothingToExplainError, RunFailedError
from explain_this.turn import IndexBusyError, take_turn

STATE = "/api/lessons"
PRICE = "/api/lessons/price"
START = "/api/lessons/start"
STOP = "/api/lessons/stop"
ASKS = (PRICE, START, STOP, COMMENT)  # what only a page of ours may post
_BUSY = "Another lesson is being priced or made. Try again when it is done."
_NOT_HELD = "That price is no longer held."
_NOT_MADE = "No lesson on this area is being made."
_SAY_WHY = (
    AreaError,
    ClaudeError,
    ConfigError,
    ModelError,
    NothingToExplainError,
    OlderMapError,
    ReviewError,
    RunFailedError,
)


class DeskError(RuntimeError):
    """Why the desk turned the page down."""


def _one_of(options: tuple[str, ...]) -> AfterValidator:
    def check(value: str) -> str:
        if value not in options:
            raise ValueError(f"must be one of {', '.join(options)}")
        return value

    return AfterValidator(check)


class Choice(BaseModel):
    """What the reader chose on the page, before asking for the price."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    map: str
    area: str
    goal: Annotated[str, _one_of(GOALS)]
    familiarity: Annotated[str, _one_of(FAMILIARITY)]
    minutes: Literal[3, 6]


class Yes(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ticket: str


@dataclass(frozen=True)
class _Offer:
    """A price shown to the reader, and all it takes to make the lesson at that price."""

    ticket: str
    ready: AreaLesson
    caller: Caller
    cfg: Config


@dataclass
class _Job:
    offer: _Offer
    state: Literal["making", "done", "failed", "stopped"] = "making"
    message: str = ""
    stop: threading.Event = field(default_factory=threading.Event)
    stopping: bool = False  # the reader pressed Stop, which `stop` alone does not say

    def is_on(self, wanted: Wanted) -> bool:
        ready = self.offer.ready
        return (ready.focus.map_slug, ready.area.id) == (wanted.map, wanted.area)

    def to_dict(self) -> dict[str, object]:
        ready, spent = self.offer.ready, self.offer.caller.log.totals()
        return {
            "map": ready.focus.map_slug,
            "area": ready.area.id,
            "title": ready.area.title,
            "state": self.state,
            "stopping": self.stopping and self.state == "making",
            "calls": spent.calls - spent.cached,
            "expected": ready.price.calls,
            "most": ready.price.most().calls,
            "cost_usd": spent.cost_usd,
            "message": self.message,
        }


def _why(exc: BaseException) -> str:
    """One line for the page: provider and network errors can run to a page of their own."""
    if isinstance(exc, _SAY_WHY):
        return str(exc)
    if isinstance(exc, RunStopped):
        return "the server was stopped"
    if isinstance(exc, BuildRefusedError):
        return next(f.message for f in exc.report.findings if f.severity == "error")
    lines = str(exc).strip().splitlines()
    return f"{type(exc).__name__}: {lines[0]}" if lines else type(exc).__name__


def _live() -> Asker:
    return ClaudeAsker(outlive_interrupt=True)  # `close` waits for calls already made


class LessonDesk:
    def __init__(
        self, repo: Path, asker: Callable[[], Asker] = _live, out: Callable[[str], None] = print
    ) -> None:
        self._repo = repo
        self._asker = asker
        self._out = out
        self._reviews = ReviewDesk(repo, out)
        self._offer: _Offer | None = None  # the latest one only
        self._job: _Job | None = None
        self._worker: threading.Thread | None = None
        self._closed = False

    def answer(self, path: str, body: bytes) -> tuple[int, dict[str, object]]:
        """The HTTP status and reply for what the page posted to one of ASKS."""
        try:
            if path == PRICE:
                return 200, self.price(Choice.model_validate_json(body))
            if path == START:
                self.start(Yes.model_validate_json(body).ticket)
            elif path == STOP:
                self.stop(Wanted.model_validate_json(body))
            else:
                self._reviews.start(Wanted.model_validate_json(body))
            return 200, {}
        except ValidationError:
            return 400, {"error": "The page sent something this server does not understand. Reload it."}
        except Exception as exc:
            return 409, {"error": str(exc) if isinstance(exc, DeskError) else _why(exc)}

    def shown(self, map_slug: str) -> dict[str, object]:
        """What the page of this map shows about lessons and the review: the lessons made, the reader's
        usual answers, the lesson being made or made last, and where the review in Plannotator stands."""
        marks = Shelf.of(self._repo).marks(map_slug)
        return {
            "marks": {area: mark.model_dump() for area, mark in marks.items()},
            "answers": usual_answers(),
            "job": self._job.to_dict() if self._job else None,
            "review": self._reviews.shown(map_slug),
        }

    def _turn(self, doing: str) -> TextIO:
        """The project's index until the file returned is closed. A page is told to try again, not kept
        waiting: a lesson takes minutes."""
        try:
            return take_turn(self._repo, f"explain-this serve, {doing}")
        except IndexBusyError as exc:
            raise DeskError(_BUSY if exc.ours else str(exc)) from exc

    def price(self, choice: Choice) -> dict[str, object]:
        with self._turn("pricing a lesson"):
            cfg = load_config()
            caller = Caller(self._asker(), store_path(self._repo), cfg.pipeline)
            answers = Answers(choice.goal, choice.familiarity, choice.minutes)
            ready = prepare_lesson(self._repo, cfg, caller, choice.map, choice.area, answers)
            offer = self._offer = _Offer(secrets.token_urlsafe(16), ready, caller, cfg)
        return {
            "ticket": offer.ticket,
            "price": ready.price.line(),
            "earlier": [e.title for e in ready.focus.earlier],
        }

    def start(self, ticket: str) -> None:
        """Make the lesson whose price carries this ticket. A ticket is good once."""
        turn = self._turn("making a lesson")
        offer = self._offer
        if offer is None or offer.ticket != ticket or self._closed:
            turn.close()
            raise DeskError(_NOT_HELD)
        self._offer = None
        self._job = _Job(offer)
        self._worker = threading.Thread(target=self._make, args=(self._job, turn), daemon=True)
        self._worker.start()  # which ends the turn when it is done

    def stop(self, wanted: Wanted) -> None:
        """Ask the model nothing more for the lesson being made on this area. Calls already made are waited
        for: their answers stay cached."""
        job = self._job
        if job is None or job.state != "making" or not job.is_on(wanted):
            raise DeskError(_NOT_MADE)
        job.stopping = True  # before `stop`, or the run could end without knowing why
        job.stop.set()

    def _make(self, job: _Job, turn: TextIO) -> None:
        offer = job.offer
        try:
            folder = make_lesson(offer.ready, offer.caller, offer.cfg, self._out, job.stop)
        except (Exception, RunStopped) as exc:
            if isinstance(exc, RunStopped) and job.stopping:
                job.message, job.state = "stopped from its page", "stopped"
            else:
                job.message, job.state = _why(exc), "failed"
            self._out(f"no lesson on {offer.ready.area.title}: {job.message}")
        else:
            job.state = "done"
            self._out(f"built {folder / 'index.html'}")
        finally:
            turn.close()

    def close(self) -> None:
        """Ask the model nothing more. Calls already made are waited for: their answers stay cached."""
        self._closed = True
        self._reviews.close()
        if self._job is not None and self._worker is not None and self._worker.is_alive():
            self._out("stopping the lesson being made")
            self._job.stop.set()
            self._worker.join()
