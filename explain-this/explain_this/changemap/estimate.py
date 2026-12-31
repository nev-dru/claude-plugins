"""The number of model calls a change map still needs and the most they could cost, worked out before the
first call so the reader can say no. Answers already in the cache are not counted: after a run that
stopped at its limit, the figure is what finishing it takes."""

import contextlib
import sqlite3
from dataclasses import dataclass

from explain_this.changemap.group import STAGE as GROUP
from explain_this.changemap.group import Grouped, group_files
from explain_this.changemap.prepare import Prepared, area_jobs
from explain_this.changemap.write import STAGE as AREA
from explain_this.changemap.write import UnwrittenError, write_area
from explain_this.config import PipelineConfig
from explain_this.cost import Cost, Shown, ask_cost, price_line
from explain_this.llm import Caller, NotCachedError
from explain_this.tokens import estimate

_GROUP_OUTPUT = 400  # tokens of the sorting answer besides its file names
_PER_FILE_OUTPUT = 14
_PER_FILE_INPUT = 20  # one line naming a file in its area's request
_AREA_OUTPUT = 1_500  # tokens of one area's answer when it is the usual length


@dataclass(frozen=True)
class Estimate:
    calls: int  # still to make when no answer has to be asked for again
    more: int  # the most there can be besides, if answers fail their checks
    cached: int  # answers a rerun already has
    areas_known: bool  # False before the files are sorted: `calls` then counts the most areas allowed
    cost: Cost  # USD at list prices
    limit_usd: float

    def most(self) -> Shown:
        return Shown(self.calls + self.more, self.cost.highest)

    def line(self) -> str:
        if self.calls == 0:
            return "Change map: every answer is already cached, so no model call is needed."
        some = "" if self.areas_known else "up to "
        left = f" ({self.cached} more already cached)" if self.cached else ""
        calls = (
            f"Change map: {some}{self.calls} model call{'' if self.calls == 1 else 's'}{left}, "
            f"and up to {self.more} more if answers fail their checks."
        )
        stopped = "the run stops and the map names any area left unfinished"
        return price_line(calls, self.cost, self.limit_usd, stopped)


def _unsorted(p: Prepared, pipeline: PipelineConfig) -> tuple[int, int, Cost]:
    """(calls, calls more, cost) before the files are sorted: one call to sort them, then at most `limit`
    areas sharing every changed unit between them. Files that both sortings leave out make one area more."""
    files = len(p.changed.rows)
    cost = ask_cost(pipeline, GROUP, estimate(p.group_request), _GROUP_OUTPUT + _PER_FILE_OUTPUT * files)
    shared = (
        min(p.material.shown_at_most(), p.limit * p.material.per_area_at_most()) + _PER_FILE_INPUT * files
    )
    area = ask_cost(pipeline, AREA, shared // p.limit + p.material.carried(), _AREA_OUTPUT)
    for _ in range(p.limit):
        cost += area
    calls = 1 + p.limit
    if files <= p.limit:  # every area holds a file, so none is left for one more
        return calls, calls, cost
    return calls, calls + 2, cost + Cost(0.0, area.highest)


def _sorted(
    conn: sqlite3.Connection, p: Prepared, peek: Caller, pipeline: PipelineConfig, grouped: Grouped
) -> tuple[int, int, Cost]:
    """(calls left, answers cached, cost) once the cache says which areas there are."""
    calls, cached, cost = 0, 1, Cost(0.0, 0.0)
    for job in area_jobs(p, grouped):
        if job.inp is None:
            continue
        try:
            with contextlib.suppress(UnwrittenError):
                write_area(peek, conn, job.inp)
            cached += 1
        except NotCachedError:
            calls += 1
            cost += ask_cost(pipeline, AREA, estimate(job.inp.request), _AREA_OUTPUT)
    return calls, cached, cost


def estimate_map(conn: sqlite3.Connection, p: Prepared, caller: Caller) -> Estimate:
    pipeline = caller.pipeline
    peek = caller.peeking()
    try:
        grouped = group_files(peek, p.group_request, p.changed.paths(), p.limit)
    except NotCachedError:
        calls, more, cost = _unsorted(p, pipeline)
        return Estimate(calls, more, 0, False, cost, pipeline.max_cost_usd)
    calls, cached, cost = _sorted(conn, p, peek, pipeline, grouped)
    return Estimate(calls, calls, cached, True, cost, pipeline.max_cost_usd)
