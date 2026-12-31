"""What the calls of one run share. Intent: "a run stops before its next model call once it has spent" its
limit; the calls and the highest cost shown to the reader hold; "finished model calls are cached", so a run
that ends early waits for the calls already made; and no stage goes on after the run is over."""

import contextlib
import threading
from pathlib import Path

import pytest
from pydantic import BaseModel

from explain_this.claude import ClaudeAsker
from explain_this.config import PipelineConfig
from explain_this.cost import Shown
from explain_this.engine import BudgetSpentError, Run, ShownSpentError
from explain_this.llm import Ask, Caller
from explain_this.store.db import open_store
from tests.model_fakes import CALL_USD, answered_by


class Reply(BaseModel):
    text: str


def asking(tmp_path: Path) -> Caller:
    store = tmp_path / "store.db"
    open_store(store).close()  # as every run does before its first call
    return Caller(ClaudeAsker(), store, PipelineConfig(), system_for=lambda stage: stage)


def reply(ask: Ask) -> str:
    return Reply(text=ask.user).model_dump_json()


def test_past_the_limit_a_cached_answer_is_still_given(tmp_path: Path) -> None:
    with answered_by(reply) as asks, Run(limit_usd=CALL_USD, at_once=1) as run:
        caller = run.limited(asking(tmp_path))
        caller.ask("review", "first", Reply)
        with pytest.raises(BudgetSpentError):
            caller.ask("review", "second", Reply)
        assert caller.ask("review", "first", Reply).text == "first"
    assert [a.user for a in asks] == ["first"]


def test_side_by_side_there_are_never_more_calls_than_were_shown(tmp_path: Path) -> None:
    """Four at once, held until all have begun, would make a fourth call if each only looked at the calls
    already over."""
    refused = threading.Event()

    def held(ask: Ask) -> str:
        assert refused.wait(timeout=20)
        return reply(ask)

    def one(caller: Caller, user: str) -> str:
        try:
            return caller.ask("review", user, Reply).text
        except ShownSpentError as exc:
            refused.set()
            return str(exc)

    with answered_by(held) as asks, Run(limit_usd=1, at_once=4, shown=Shown(3, 1.0)) as run:
        caller = run.limited(asking(tmp_path))
        said = run.each(lambda user: one(caller, user), ["a", "b", "c", "d"])
    assert len(asks) == 3
    assert "stopped at the most model calls it was shown to take, 3" in said


def test_no_call_starts_once_the_highest_cost_shown_is_spent(tmp_path: Path) -> None:
    shown = Shown(calls=9, usd=2 * CALL_USD)
    with answered_by(reply) as asks, Run(limit_usd=1, at_once=1, shown=shown) as run:
        caller = run.limited(asking(tmp_path))
        caller.ask("review", "first", Reply)
        caller.ask("review", "second", Reply)
        with pytest.raises(ShownSpentError, match=r"highest cost it was shown to have, \$0\.02"):
            caller.ask("review", "third", Reply)
    assert [a.user for a in asks] == ["first", "second"]


def test_calls_run_side_by_side_up_to_the_number_allowed(tmp_path: Path) -> None:
    pair = threading.Barrier(2)  # breaks unless two calls are being made at the same time
    third = threading.Event()
    going: list[str] = []

    def paired(ask: Ask) -> str:
        going.append(ask.user)
        if len(going) > 2:
            third.set()
        pair.wait(timeout=20)
        third.wait(timeout=0.2)  # time for a call too many to begin
        going.remove(ask.user)
        return reply(ask)

    with answered_by(paired), Run(limit_usd=1, at_once=2) as run:
        caller = run.limited(asking(tmp_path))
        texts = run.each(lambda user: caller.ask("review", user, Reply).text, ["a", "b", "c", "d"])
    assert texts == ["a", "b", "c", "d"]
    assert not third.is_set()


def test_after_a_failure_no_call_starts_and_the_failure_is_what_is_raised(tmp_path: Path) -> None:
    """Even by a stage that takes any failed call for a note and goes on to its next one. The call already
    made is waited for, and its answer kept."""
    made, failed = threading.Event(), threading.Event()

    def answer(ask: Ask) -> str:
        made.set()
        assert failed.wait(timeout=20)
        return reply(ask)

    def patient(caller: Caller) -> None:
        for user in ("already made", "after the failure"):
            with contextlib.suppress(Exception):
                caller.ask("review", user, Reply)

    def broken(_: Caller) -> None:
        assert made.wait(timeout=20)
        raise ValueError("no such table: llm_cache")

    with answered_by(answer) as asks, Run(limit_usd=1, at_once=2) as run:
        caller = run.limited(asking(tmp_path))
        going_on = run.start(patient, caller)
        breaking = run.start(broken, caller)
        assert breaking.exception(timeout=20)
        failed.set()
        with pytest.raises(ValueError, match="no such table"):
            run.wait(going_on, breaking)
        assert [a.user for a in asks] == ["already made"]
        asking(tmp_path).ask("review", "already made", Reply)
    assert len(asks) == 1


def test_a_run_that_is_interrupted_drops_the_work_not_yet_started(tmp_path: Path) -> None:
    started, let_go = threading.Event(), threading.Event()

    def answer(ask: Ask) -> str:
        started.set()
        assert let_go.wait(timeout=20)
        return reply(ask)

    with answered_by(answer) as asks, pytest.raises(KeyboardInterrupt), Run(limit_usd=1, at_once=1) as run:
        caller = run.limited(asking(tmp_path))
        for user in ("a", "b", "c"):
            run.start(lambda user: caller.ask("review", user, Reply), user)
        assert started.wait(timeout=20)
        threading.Timer(0.05, let_go.set).start()
        raise KeyboardInterrupt
    assert [a.user for a in asks] == ["a"]
