"""What the model is shown of a file instead of all of it, made in code at no cost: a document as its
headings with the first line under each, a long definition as its first lines, and the changed lines that
sit outside every definition. Every line shown is the file's own text, so a quote taken from it still
checks against the whole unit."""

import json
import re
import sqlite3
from dataclasses import dataclass

from explain_this.pipeline.concepts import Unit
from explain_this.tokens import estimate

_HEADING = re.compile(r"^(#{1,6})\s+\S")
_FENCE = re.compile(r"^\s*(```|~~~)")
_WIDTH = 240  # characters of one outline line shown
_SHORT = 12  # a changed passage of a document this many lines long is shown whole
_NUMBERED = "the number before each line is not part of it"


@dataclass(frozen=True)
class Shown:
    """One unit as the model sees it: all of it, or only the listed lines of it."""

    unit: Unit
    lines: list[tuple[int, str]] | None = None  # (line in the file, text); None when shown whole
    note: str = ""

    def whole(self) -> bool:
        return self.lines is None

    def render(self) -> str:
        if self.lines is None:
            return self.unit.render()
        head = self.unit.render().split("\n", 1)[0]
        body = "\n".join(f"{n:>5}  {text}" for n, text in self.lines)
        return f"{head}  [{self.note}]\n{body}"

    def cost(self) -> int:
        return estimate(self.render())


def _total(unit: Unit) -> int:
    return unit.text.count("\n") + (0 if unit.text.endswith("\n") or not unit.text else 1)


def head_of(unit: Unit, cap: int) -> Shown:
    """The first `cap` lines of a unit, or all of it when it is no longer than that."""
    rows = unit.text.split("\n")
    total = _total(unit)
    if total <= cap:
        return Shown(unit)
    lines = [(unit.start_line + i, text) for i, text in enumerate(rows[:cap])]
    return Shown(unit, lines, f"first {cap} of {total} lines; {_NUMBERED}")


def _ranked(unit: Unit) -> list[tuple[float, int, str]]:
    """(rank, line, text) for each heading and the first line of text under it; a lower rank is kept first."""
    out: list[tuple[float, int, str]] = []
    depth: float | None = None
    fenced = False
    for i, text in enumerate(unit.text.split("\n")):
        if _FENCE.match(text):
            fenced = not fenced
            continue
        if fenced or not text.strip():
            continue
        if m := _HEADING.match(text):
            depth = float(len(m[1]))
            out.append((depth, unit.start_line + i, text[:_WIDTH]))
        elif depth is not None:
            out.append((depth + 0.5, unit.start_line + i, text[:_WIDTH]))
            depth = None
    return out


def outline(unit: Unit, cap: int) -> Shown:
    """A document as at most `cap` lines: headings first, shallowest first, each with the line under it.
    A document without headings is shown by its first lines."""
    ranked = _ranked(unit)
    if not ranked or _total(unit) <= min(cap, _SHORT):
        return head_of(unit, cap)
    kept = sorted(sorted(ranked, key=lambda r: (r[0], r[1]))[:cap], key=lambda r: r[1])
    note = f"outline: {len(kept)} of {_total(unit)} lines; {_NUMBERED}"
    return Shown(unit, [(n, text) for _, n, text in kept], note)


@dataclass(frozen=True)
class Gap:
    """The lines of a changed hunk that sit outside every changed definition: a comment above a constant,
    a module's docstring, imports. The definitions are shown as their own units, so without this the
    comment that says why would never reach the model."""

    unit: Unit  # the hunk
    lines: list[tuple[int, str]]

    @property
    def key(self) -> str:
        return self.unit.key

    @property
    def path(self) -> str:
        return self.unit.path

    @property
    def start_line(self) -> int:
        return self.unit.start_line


def gap_of(gap: Gap, cap: int) -> Shown:
    kept = gap.lines[:cap]
    some = "" if len(kept) == len(gap.lines) else f"the first {len(kept)} of "
    return Shown(gap.unit, kept, f"{some}the changed lines outside any definition; {_NUMBERED}")


def _covered(units: list[Unit], hunk_keys: set[str]) -> dict[str, set[int]]:
    """The lines of each path that sit inside a definition `units` shows."""
    covered: dict[str, set[int]] = {}
    for u in units:
        if u.key not in hunk_keys:
            covered.setdefault(u.path, set()).update(range(u.start_line, u.start_line + _total(u)))
    return covered


def _outside(start: int, body: str, inside: set[int]) -> list[tuple[int, str]]:
    return [
        (start + i, text)
        for i, text in enumerate(body.split("\n"))
        if text.strip() and start + i not in inside
    ]


def gaps(conn: sqlite3.Connection, units: list[Unit]) -> list[Gap]:
    """A gap for each new-side hunk that `units` shows only through the definitions it changes."""
    hunks = conn.execute(
        "SELECT key, path, start_line, body, attrs FROM nodes WHERE kind = 'hunk' ORDER BY path, start_line"
    ).fetchall()
    shown = {u.key for u in units}
    covered = _covered(units, {str(h["key"]) for h in hunks})
    out: list[Gap] = []
    for h in hunks:
        if h["key"] in shown or json.loads(h["attrs"] or "{}").get("side") == "old":
            continue
        start, body = int(h["start_line"]), str(h["body"] or "")
        if lines := _outside(start, body, covered.get(h["path"], set())):
            unit = Unit(str(h["key"]), str(h["path"]), start, "new code outside any definition", body)
            out.append(Gap(unit, lines))
    return out
