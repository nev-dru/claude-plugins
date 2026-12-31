"""Draw a change map: one call sorts the files into areas, then one call for each area, in parallel, writes
its sentences. Every answer is cached, so a rerun repeats only the calls that never finished. An area
whose call the cost limit refused, or whose answer could not be read or checked, is kept on the map as
unfinished with the facts code found: the page is built whatever happens after the files are sorted."""

import json
import re
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from explain_this.adapters.git import ChangeSet, span
from explain_this.changemap.group import Grouped, group_files
from explain_this.changemap.model import Area, ChangeMap, Place, Sentence, Usage
from explain_this.changemap.page import build_page
from explain_this.changemap.prepare import AreaJob, Prepared, area_jobs
from explain_this.changemap.write import UnwrittenError, write_area
from explain_this.config import Config
from explain_this.cost import Shown
from explain_this.engine import BudgetSpentError, Run, ShownSpentError
from explain_this.llm import Caller, ModelError
from explain_this.store.db import open_store

_AT_LIMIT = "the run stopped at its cost limit before this area was written"
_AT = re.compile(r"^(.+?):(\d+)(?=\s|$)")
_BLIND_PLACES = 6
_NAMED_ONLY = "These files are named, not explained: nothing in them is sent to the model."


@dataclass(frozen=True)
class MapJob:
    prepared: Prepared
    caller: Caller


@dataclass(frozen=True)
class AreaTask:
    run: MapJob
    job: AreaJob


@dataclass(frozen=True)
class Drawn:
    title: str
    areas: list[Area]


@dataclass(frozen=True)
class MapResult:
    folder: Path
    areas: list[Area]
    unfinished: list[str]  # titles
    spent_usd: float


def _base(job: AreaJob) -> Area:
    """The area as code alone knows it."""
    f = job.facts
    return Area(
        id=job.id,
        title=job.title,
        files=job.rows,
        finished=False,
        blast=f.blast,
        surface=f.surface,
        edit=f.edit,
        tests=f.tests,
        more_tests=f.more_tests,
        key=job.key,
    )


def _unfinished(job: AreaJob, why: str) -> Area:
    return _base(job).model_copy(update={"note": why})


def _group(run: MapJob) -> Grouped:
    p = run.prepared
    return group_files(run.caller, p.group_request, p.changed.paths(), p.limit, give_up=(BudgetSpentError,))


def _area(task: AreaTask) -> Area:
    job, caller = task.job, task.run.caller
    if job.inp is None:
        return _base(job).model_copy(update={"finished": True, "what": [Sentence(text=_NAMED_ONLY)]})
    with caller.tracking() as keys, closing(open_store(caller.store_path)) as conn:
        try:
            written = write_area(caller, conn, job.inp, give_up=(BudgetSpentError,))
        except ShownSpentError as exc:
            return _unfinished(job, f"the run {exc}, before this area was written")
        except BudgetSpentError:
            return _unfinished(job, _AT_LIMIT)
        except (UnwrittenError, ModelError) as exc:
            caller.forget(keys)  # a rerun asks again instead of reading the same answer
            return _unfinished(job, str(exc).splitlines()[0])
    return _base(job).model_copy(
        update={
            "finished": True,
            "what": written.what,
            "why": written.why,
            "after": written.after,
            "edit": written.edit or job.facts.edit,
        }
    )


def draw_map(work: Run, asked: MapJob) -> Drawn:
    run = replace(asked, caller=work.limited(asked.caller))
    [grouped] = work.each(_group, [run])
    areas = work.each(_area, [AreaTask(run, job) for job in area_jobs(run.prepared, grouped)])
    return Drawn(grouped.title, areas)


def map_slug(cs: ChangeSet) -> str:
    if cs.dirty:
        return "map-wip"
    return f"map-{cs.base[:7]}-{cs.head[:7]}" if cs.base else f"map-{cs.head[:7]}"


def _example_place(example: str) -> Place | None:
    """Where a blind spot's example points: `path:line`, with or without words after it, or a bare path."""
    if at := _AT.match(example):
        return Place(path=at[1], line=int(at[2]))
    return None if " " in example else Place(path=example)


def _blind(p: Prepared) -> list[Sentence]:
    out: list[Sentence] = []
    for b in p.blast.cannot_see:
        places = [place for e in b.examples if (place := _example_place(e)) is not None]
        out.append(Sentence(text=f"{b.what}. {b.why}", places=places[:_BLIND_PLACES]))
    return out


def run_map(
    p: Prepared, caller: Caller, cfg: Config, slug: str | None = None, shown: Shown | None = None
) -> MapResult:
    """`shown` is the most the reader was told the map takes."""
    try:
        with Run(cfg.pipeline.max_cost_usd, cfg.pipeline.concurrency, shown=shown) as limits:
            drawn = draw_map(limits, MapJob(p, caller))
    except BudgetSpentError as exc:  # only the first call can meet it: nothing is sorted, so nothing to show
        raise ModelError(f"{exc}, before the files were sorted") from exc
    spent = caller.log.totals()
    cmap = ChangeMap(
        title=drawn.title,
        change=p.change,
        rev_range=span(p.cs),
        head=p.cs.head_sha[:7],
        repo=str(p.repo.resolve()),
        editor=cfg.map.editor_url,
        built_at=datetime.now(UTC).isoformat(),
        totals=p.changed.totals,
        areas=drawn.areas,
        not_read=p.changed.not_read,
        blind=_blind(p),
        usage=Usage(calls=spent.calls, cached=spent.cached, cost_usd=spent.cost_usd),
    )
    folder = build_page(p.repo, slug or map_slug(p.cs), cmap)
    (folder / "work" / "usage.json").write_text(json.dumps(caller.log.to_dict(), indent=2))
    unfinished = [a.title for a in drawn.areas if not a.finished]
    return MapResult(folder, drawn.areas, unfinished, spent.cost_usd)
