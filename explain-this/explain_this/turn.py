"""Taking turns with a project's index. It holds one change at a time, and a lesson or a map goes back to it
for minutes, so a command that reads a change into it keeps it until it is done with that change. It keeps it
while it asks its user something too, so a question waits only so long for its answer."""

import fcntl
import os
import select
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import TextIO

from explain_this.paths import store_path

_LOCK = "index.lock"  # never deleted: a command waiting on a deleted file would not see the next one's
_POLL_SECONDS = 0.2
ANSWER_MINUTES: float = 10


class IndexBusyError(RuntimeError):
    """Another command has the index."""

    def __init__(self, holder: str) -> None:
        pid, _, user = holder.partition("\n")
        self.user = user or "another explain-this command"  # it has yet to write its name
        self.ours = pid == str(os.getpid())
        super().__init__(f"{self.user} is using this repository. Try again when it is done.")


def _lock_file(repo: Path) -> TextIO:
    path = store_path(repo).with_name(_LOCK)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path.open("a+", encoding="utf-8")


def _signed(lock: TextIO, user: str) -> TextIO:
    pid = os.getpid()
    lock.truncate(0)
    lock.write(f"{pid}\n{user} (process {pid}, started {datetime.now():%Y-%m-%d %H:%M})")
    lock.flush()
    return lock


def take_turn(repo: Path, user: str) -> TextIO:
    """The index for `user` until the file returned is closed, or IndexBusyError. The system closes it for
    a command that crashed or was killed, so none can leave the project locked."""
    lock = _lock_file(repo)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.seek(0)
        holder = lock.read()
        lock.close()
        raise IndexBusyError(holder) from None
    return _signed(lock, user)


def _wait_turn(repo: Path, user: str) -> TextIO:
    told = ""
    while True:
        try:
            return take_turn(repo, user)
        except IndexBusyError as exc:
            if exc.user != told:
                told = exc.user
                print(
                    f"Waiting for another command in this repository to finish: {told}. "
                    "If it is asking a question, answer it there: without an answer it ends after "
                    f"{ANSWER_MINUTES:g} minutes. Ctrl+C stops waiting.",
                    file=sys.stderr,
                    flush=True,
                )
        # Not a lock call that blocks: a Ctrl+C just before one begins goes unnoticed until the turn comes.
        time.sleep(_POLL_SECONDS)


@contextmanager
def in_turn(repo: Path, command: str) -> Generator[None]:
    """Run a command's block with the index to itself, after whichever command has it now."""
    try:
        turn = _wait_turn(repo, f"explain-this {command}")
    except KeyboardInterrupt:
        print("stopped waiting. Nothing was made.", file=sys.stderr)
        raise SystemExit(130) from None
    with turn:
        yield


def ask_user(question: str) -> str:
    """What the user types on the terminal. Left without an answer, the command ends: others may be waiting
    for the index it keeps."""
    print(question, end="", flush=True)
    # A terminal hands over whole lines, so there is something to read only once Enter was pressed.
    answered, _, _ = select.select([sys.stdin], [], [], ANSWER_MINUTES * 60)
    if not answered:
        print(
            f"\nNo answer in {ANSWER_MINUTES:g} minutes, so this command ended and holds nobody up. "
            "Nothing was made. Run it again when you are ready.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return input()
