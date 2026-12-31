"""A lesson on one area of a change map, made when the reader asks for it. Getting one ready reads the
change again and works out the price without a model call; making it is a second step, taken on a yes."""

import hashlib
import json
import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from explain_this.adapters.code import CodeAdapter
from explain_this.changemap.lessons import LessonRecord, Shelf, area_key, lesson_slug, lesson_units
from explain_this.changemap.model import Area, ChangeMap
from explain_this.changemap.older import with_keys, with_range
from explain_this.config import Config
from explain_this.llm import Caller
from explain_this.models import ConceptMap, Lesson
from explain_this.pipeline.concepts import Unit, change_units
from explain_this.pipeline.focus import EDITED, EarlierLesson, Focus
from explain_this.pipeline.intake import Intake, Prompter, Scope, change_text, resolve_intake
from explain_this.pipeline.price import LessonPrice, price_lesson
from explain_this.pipeline.run import RunJob, run_lesson
from explain_this.store.db import open_store
from explain_this.verify.core_rules import citation_problem


class AreaError(RuntimeError):
    """Why an area's lesson cannot be made, and what to do about it."""


@dataclass(frozen=True)
class Answers:
    """What the reader chose; None falls back to the remembered answer, then to `prompter`."""

    goal: str | None = None
    familiarity: str | None = None
    minutes: int | None = None
    prompter: Prompter | None = None


@dataclass(frozen=True)
class AreaLesson:
    area: Area
    intake: Intake
    scope: Scope
    focus: Focus
    price: LessonPrice


def open_map(repo: Path, map_slug: str) -> ChangeMap:
    cmap = Shelf.of(repo).read_map(map_slug)
    if cmap is None:
        raise AreaError(
            "There is no change map of this change yet. Draw it with explain-this map, which names the areas."
        )
    return with_range(repo, map_slug, cmap)


def find_area(cmap: ChangeMap, wanted: str) -> Area:
    """`wanted` is an area's id, or only its number."""
    area = next((a for a in cmap.areas if wanted.lower() in (a.id, a.id.removeprefix("a"))), None)
    if area is None:
        names = "\n".join(f"  {a.id}  {a.title}" for a in cmap.areas)
        raise AreaError(f"The change map has no area {wanted}. Its areas are:\n{names}")
    if not area.key:
        raise AreaError(
            f"{area.title} holds only files the map names without reading, such as lock files and test data: "
            "there is nothing to teach from."
        )
    return area


def _earlier(
    conn: sqlite3.Connection, shelf: Shelf, map_slug: str, cmap: ChangeMap, area: Area
) -> list[EarlierLesson]:
    """The lessons on this map's other areas made before this area's own, oldest first, so making this one
    again asks what it asked the first time. An idea whose quote is no longer in the code is left out."""
    records = shelf.records(map_slug, cmap)
    mine = records.pop(area.id, None)
    before = [r for r in records.values() if mine is None or r.made_at < mine.made_at]
    out: list[EarlierLesson] = []
    for r in sorted(before, key=lambda r: r.made_at):
        ideas = [c for c in r.concepts if not any(citation_problem(conn, ci) for ci in c.citations)]
        if ideas:
            out.append(EarlierLesson(lesson_slug(map_slug, r.key), r.title, ideas))
    return out


def _change_read(repo: Path, conn: sqlite3.Connection, cmap: ChangeMap) -> list[Unit]:
    """The map's changed code. A range of commits never changes, so it is read from git only when the index
    holds another change: on a large one that takes seconds, for every choice a price is asked for."""
    units = change_units(conn)
    held = all(area_key(units, {f.path for f in a.files}) == a.key for a in cmap.areas)
    if held and cmap.rev_range is not None:
        return units
    CodeAdapter(repo, cmap.rev_range).load(str(repo), conn)
    return change_units(conn)


def _focus(repo: Path, store: Path, map_slug: str, cmap: ChangeMap, area: Area) -> Focus:
    paths = frozenset(f.path for f in area.files)
    with closing(open_store(store)) as conn:
        units = _change_read(repo, conn, cmap)
        if area_key(units, paths) != area.key:
            raise AreaError(EDITED)
        earlier = _earlier(conn, Shelf.of(repo), map_slug, cmap, area)
    return Focus(map_slug, area.id, area.key, area.title, paths, lesson_units(units, paths), earlier)


def prepare_lesson(
    repo: Path, cfg: Config, caller: Caller, map_slug: str, wanted: str, answers: Answers
) -> AreaLesson:
    cmap = with_keys(repo, caller.store_path, map_slug, open_map(repo, map_slug))
    area = find_area(cmap, wanted)
    focus = _focus(repo, caller.store_path, map_slug, cmap, area)
    scope = Scope(
        description=cmap.change,
        head=cmap.head,
        files=sorted({u.path for u in focus.units}),
        untracked=[],
        secret_like=[],
        hunks=len(focus.units),
        changed_lines=sum(f.added + f.removed for f in area.files),
    )
    intake = resolve_intake(
        repo,
        cmap.rev_range,
        scope,
        goal=answers.goal,
        familiarity=answers.familiarity,
        minutes=answers.minutes,
        slug=lesson_slug(map_slug, area.key),
        prompter=answers.prompter,
    )
    intake = replace(intake, change=change_text(scope, area.title))
    price = price_lesson(RunJob(intake, caller.store_path, 0, caller, cfg, focus))
    return AreaLesson(area, intake, scope, focus, price)


def _record(shelf: Shelf, ready: AreaLesson, folder: Path) -> LessonRecord:
    lesson = Lesson.model_validate_json((folder / "work" / "lesson.json").read_text("utf-8"))
    by_id = ConceptMap.model_validate_json((folder / "work" / "concepts.json").read_text("utf-8")).by_id()
    taught = json.dumps([x.model_dump(mode="json") for x in (*lesson.steps, *lesson.questions)])
    content = hashlib.sha256(taught.encode()).hexdigest()[:16]
    old = shelf.record(folder.name)
    return LessonRecord(
        map=ready.focus.map_slug,
        key=ready.area.key,
        title=ready.area.title,
        steps=len(lesson.steps),
        made_at=old.made_at if old else datetime.now(UTC).isoformat(),
        content=content,
        builds=[*(old.builds if old and old.content == content else []), shelf.last_build(folder.name)],
        concepts=[by_id[c] for s in lesson.steps for c in s.introduces],
    )


def make_lesson(
    ready: AreaLesson,
    caller: Caller,
    cfg: Config,
    out: Callable[[str], None] = print,
    stop: threading.Event | None = None,
) -> Path:
    """Spends model calls: only after the reader has seen `ready.price` and said yes."""
    folder = run_lesson(ready.intake, ready.scope, caller, cfg, out, ready.focus, stop, ready.price.most())
    shelf = Shelf.of(ready.intake.repo)
    shelf.save_record(_record(shelf, ready, folder))
    return folder
