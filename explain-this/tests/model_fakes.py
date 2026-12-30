"""Model stand-ins for tests: no network, no live model."""

import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from unittest import mock

from explain_this.claude import ClaudeAsker
from explain_this.llm import Answer, Ask

Reply = str | Callable[[Ask], str]


class ScriptedAsker:
    """Answers each stage from its scripted replies, in order. A callable reply is a router: it is never
    used up, and answers every later call to that stage. Records every Ask."""

    def __init__(self, replies: dict[str, list[Reply]]) -> None:
        self.replies = {stage: list(r) for stage, r in replies.items()}
        self.asks: list[Ask] = []
        self._lock = threading.Lock()

    def __call__(self, ask: Ask) -> Answer:
        with self._lock:
            self.asks.append(ask)
            queue = self.replies.get(ask.stage) or []
            if not queue:
                raise AssertionError(f"unexpected {ask.stage} call")
            head = queue[0]
            if isinstance(head, str):
                queue.pop(0)
                content = head
            else:
                content = head(ask)
        return Answer(content, "scripted", len(ask.user) // 4, len(content) // 4, 0.0)

    def count(self, stage: str) -> int:
        return sum(1 for a in self.asks if a.stage == stage)


CALL_USD = 0.01


@contextmanager
def answered_by(route: Callable[[Ask], str]) -> Generator[list[Ask]]:
    """`route` in place of Claude Code, wherever a live call would be made: every answer costs CALL_USD.
    Gives what was asked, in order."""
    asks: list[Ask] = []
    lock = threading.Lock()

    def answer(_: ClaudeAsker, ask: Ask) -> Answer:
        with lock:
            asks.append(ask)
        return Answer(route(ask), "claude-fake", len(ask.user) // 4, 100, CALL_USD)

    with mock.patch.object(ClaudeAsker, "__call__", answer):
        yield asks
