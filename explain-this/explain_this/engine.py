"""One model run: its jobs work side by side, and all their calls share a cost limit and a stop."""

import threading
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from typing import Any, Self

from explain_this.llm import Answer, Ask, Caller


class BudgetSpentError(RuntimeError):
    """The run has spent its limit, so this call was not made."""


class RunStopped(BaseException):
    """The run is over, so this call was not made. Not an Exception: a stage that turns a failed call into a
    note must not carry on past it."""


class Run:
    """No call starts once `limit_usd` is spent, `stop` is set or a job has failed. Calls already made are
    waited for, so their answers are cached; up to `at_once` of them can end above the limit."""

    def __init__(self, limit_usd: float, at_once: int, stop: threading.Event | None = None) -> None:
        self._limit = limit_usd
        self._spent = 0.0
        self._stop = stop or threading.Event()
        self._failed = threading.Event()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(at_once, "explain-this")

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: type[BaseException] | None, *_: object) -> None:
        if kind is not None:
            self._failed.set()
        self._pool.shutdown(cancel_futures=True)

    def limited(self, caller: Caller) -> Caller:
        """The same caller, cache and log, asking within this run. A cached answer is free, so it is given
        even past the limit."""
        inner = caller.asker

        def ask(question: Ask) -> Answer:
            self._check_going()
            if self._spent >= self._limit:
                raise BudgetSpentError(f"${self._spent:.2f} spent of ${self._limit:.2f}")
            answer = inner(question)
            with self._lock:
                self._spent += answer.cost_usd
            return answer

        return replace(caller, asker=ask)

    def start[T, R](self, work: Callable[[T], R], task: T) -> Future[R]:
        return self._pool.submit(self._job, work, task)

    def wait(self, *jobs: Future[Any]) -> None:
        """Until all are over. Raises the failure that stopped the others, not their being stopped."""
        errors = [exc for job in jobs if (exc := job.exception()) is not None]
        if errors:
            raise next((exc for exc in errors if not isinstance(exc, RunStopped)), errors[0])

    def each[T, R](self, work: Callable[[T], R], tasks: Iterable[T]) -> list[R]:
        """`work` on every task, side by side; the results in the order of the tasks."""
        jobs = [self.start(work, task) for task in tasks]
        self.wait(*jobs)
        return [job.result() for job in jobs]

    def _check_going(self) -> None:
        if self._stop.is_set() or self._failed.is_set():
            raise RunStopped

    def _job[T, R](self, work: Callable[[T], R], task: T) -> R:
        self._check_going()
        try:
            return work(task)
        except BaseException:
            self._failed.set()
            raise
