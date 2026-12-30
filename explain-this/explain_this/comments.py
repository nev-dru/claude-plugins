"""Line comments on a mapped change, written in Plannotator. The served page opens the review on that very
change, and `explain-this comments` waits for what the reader sends, so a coding session can act on it."""

import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from explain_this.adapters.git import EMPTY_TREE, head_sha, is_dirty, patch
from explain_this.changemap.lessons import Shelf
from explain_this.changemap.model import ChangeMap
from explain_this.changemap.older import with_range
from explain_this.paths import project_dir

COMMENT = "/api/comments/start"
_POLL_SECONDS = 0.5
_LINK = re.compile(r"https?://\S+")
_MOVED_ON = (
    "The uncommitted changes on this map were committed or undone since it was drawn. Draw the map again to "
    "comment on the change as it stands."
)


class ReviewError(RuntimeError):
    """Why no review was opened."""


class Wanted(BaseModel):
    """The area whose button the reader pressed: to comment on it, or to stop its lesson."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    map: str
    area: str


class _Outcome(BaseModel):
    """The last line of `plannotator review --json`."""

    decision: Literal["approved", "annotated", "dismissed"]
    message: str


class Inbox:
    """What readers sent from Plannotator and no session has read yet."""

    def __init__(self, repo: Path) -> None:
        self._folder = project_dir(repo) / "comments"

    def put(self, text: str) -> str:
        """Keep `text`, and return the name `holds` knows it by."""
        self._folder.mkdir(parents=True, exist_ok=True)
        name = f"{time.time_ns()}.md"
        part = self._folder / f"{name}.part"  # renamed when whole: a waiting reader takes what it finds
        part.write_text(text, encoding="utf-8")
        part.rename(self._folder / name)
        return name

    def holds(self, name: str) -> bool:
        return (self._folder / name).exists()

    def take(self) -> list[str]:
        """Everything unread, oldest first. Two sessions may wait at once: the one that removes a comment
        is the one that has it."""
        taken: list[str] = []
        for path in sorted(self._folder.glob("*.md")):
            with suppress(FileNotFoundError):
                text = path.read_text(encoding="utf-8")
                path.unlink()
                taken.append(text)
        return taken

    def wait(self) -> list[str]:
        while not (taken := self.take()):
            time.sleep(_POLL_SECONDS)
        return taken


@dataclass
class _Review:
    map_slug: str
    area: str  # its title
    proc: subprocess.Popen[bytes]
    state: Literal["opening", "open", "sent", "closed", "failed"] = "opening"
    url: str = ""
    message: str = ""
    kept_as: str = ""  # its comments' name in the inbox


def _same_change(repo: Path, cmap: ChangeMap) -> tuple[list[str], bytes | None]:
    """What makes Plannotator show exactly the change on this map: its arguments, and the diff to hand it
    when it has no name for the change. A diff handed over shows no code around the changed lines."""
    if cmap.rev_range is None:
        if not is_dirty(repo) or not (head_sha(repo) or "").startswith(cmap.head):
            raise ReviewError(_MOVED_ON)
        return ["--git", "--diff-type", "uncommitted", str(repo)], None
    base, _, tip = cmap.rev_range.partition("..")
    if tip == head_sha(repo) and base != EMPTY_TREE:
        return ["--git", "--diff-type", "branch", "--base", base, str(repo)], None
    return ["--patch-file", "-"], patch(repo, base, tip)


class ReviewDesk:
    """Opens Plannotator for the served page, one review at a time, and keeps what comes back."""

    def __init__(self, repo: Path, out: Callable[[str], None]) -> None:
        self._repo = repo
        self._out = out
        self._inbox = Inbox(repo)
        self._opening = threading.Lock()
        self._review: _Review | None = None

    def shown(self, map_slug: str) -> dict[str, object] | None:
        """Where the review of this map stands, or None when Plannotator is not installed."""
        if shutil.which("plannotator") is None:
            return None
        review = self._review
        if review is None or review.map_slug != map_slug:
            return {"state": "none"}
        unread = review.state == "sent" and self._inbox.holds(review.kept_as)
        return {"state": review.state, "url": review.url, "message": review.message, "unread": unread}

    def start(self, wanted: Wanted) -> None:
        cmap = Shelf.of(self._repo).read_map(wanted.map)
        area = next((a for a in cmap.areas if a.id == wanted.area), None) if cmap else None
        if cmap is None or area is None:
            raise ReviewError("This map was drawn again since the page was opened. Reload the page.")
        with self._opening:
            if self._review is not None and self._review.state in ("opening", "open"):
                raise ReviewError("A review is already open in Plannotator. Send or close that one first.")
            program = shutil.which("plannotator")
            if program is None:
                raise ReviewError("Plannotator is no longer installed.")
            same, diff = _same_change(self._repo, with_range(self._repo, wanted.map, cmap))
            proc = subprocess.Popen(
                [program, "review", "--json", "--title", f"Comments on {area.title}", *same],
                stdin=subprocess.DEVNULL if diff is None else subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            review = self._review = _Review(wanted.map, area.title, proc)
        threading.Thread(target=self._follow, args=(review, diff), daemon=True).start()

    def _follow(self, review: _Review, diff: bytes | None) -> None:
        proc, said = review.proc, [""]
        if proc.stdin is not None:
            with suppress(BrokenPipeError), proc.stdin as pipe:
                pipe.write(diff or b"")
        for raw in proc.stdout or ():
            line = raw.decode("utf-8", "replace").strip()
            if not review.url and (link := _LINK.search(line)):
                review.url, review.state = link[0], "open"
            elif line:
                said.append(line)
        proc.wait()
        self._end(review, said)

    def _end(self, review: _Review, said: list[str]) -> None:
        try:
            outcome = _Outcome.model_validate_json(said[-1])
        except ValidationError:  # it says why first, then what to type instead
            review.message, review.state = "".join(said[:2]), "failed"
            self._out(f"Plannotator stopped. {review.message}")
            return
        if outcome.decision == "dismissed":
            review.state = "closed"
            return
        review.kept_as = self._inbox.put(
            f"From Plannotator, on the change map {review.map_slug}. The review was opened from the area "
            f"{review.area}.\n\n{outcome.message}"
        )
        review.state = "sent"
        self._out("comments came in from Plannotator: explain-this comments prints them")

    def close(self) -> None:
        """End a review still open: nothing would keep what it sends. Plannotator saves its comments as a
        draft."""
        if self._review is not None:
            self._review.proc.terminate()
