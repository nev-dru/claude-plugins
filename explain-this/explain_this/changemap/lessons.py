"""The lessons made for a map's areas: which changed code each may be shown, where it is kept, and the marks
the map's page shows beside an area. A lesson belongs to an area by the area's key, not its number: drawing
the map again may number the areas differently, and an edit may change what an area holds."""

import json
from collections.abc import Collection, Iterable
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from explain_this.build_lesson import slugify
from explain_this.changemap.digest import outline
from explain_this.changemap.files import first_sent
from explain_this.changemap.model import ChangeMap
from explain_this.models import Concept
from explain_this.paths import project_dir, project_id
from explain_this.pipeline.concepts import Unit
from explain_this.pipeline.focus import fingerprint
from explain_this.store.db import open_learner

MARKS_FILE = "map-lessons.js"
_RECORD = "area.json"
_OUTLINE_LINES = 60


def _outlined(unit: Unit) -> Unit:
    shown = outline(unit, _OUTLINE_LINES)
    if shown.lines is None:
        return unit
    text = "\n".join(line for _, line in shown.lines)
    return replace(unit, label=f"{unit.label}, only {len(shown.lines)} lines of it", text=text)


def lesson_units(units: Iterable[Unit], paths: Collection[str]) -> list[Unit]:
    """What a lesson on these files may teach from, the same files the map's own calls were shown: code in
    full, a document as its outline, lock files and test data not at all."""
    out: list[Unit] = []
    for u in units:
        how = first_sent(u.path)
        if u.path not in paths or how == "summary":
            continue
        if how == "full":
            out.append(u)
        elif u.label == "new code":  # an outline is of a document as it now stands
            out.append(_outlined(u))
    return out


def area_key(units: Iterable[Unit], paths: Collection[str]) -> str:
    """The fingerprint of these files' changed code, or "" when a lesson would have nothing to teach from."""
    mine = [u for u in units if u.path in paths]
    return fingerprint(mine, paths) if lesson_units(mine, paths) else ""


class LessonRecord(BaseModel):
    """What the map, and the lessons made after it, need to know about one area's lesson."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    map: str
    key: str
    title: str  # the area's
    steps: int
    made_at: str  # when it was first made: the lessons it may build on are the ones before
    content: str  # a digest of its steps and questions
    builds: list[str]  # every build with this content: finishing any of them finishes the lesson
    concepts: list[Concept]  # what it teaches, in order


class Mark(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    slug: str  # the lesson's folder, beside the map's
    steps: int
    finished: bool


def lesson_slug(map_slug: str, key: str) -> str:
    return f"{map_slug}-{key}"


@dataclass(frozen=True)
class Shelf:
    """One project's folder of maps and lessons."""

    root: Path
    project: str

    @staticmethod
    def of(repo: Path) -> "Shelf":
        return Shelf(project_dir(repo) / "lessons", project_id(repo))

    def read_map(self, slug: str) -> ChangeMap | None:
        if slug != slugify(slug):  # a name from the page's address or the command line, never a path
            return None
        try:
            return ChangeMap.model_validate_json((self.root / slug / "work" / "map.json").read_text("utf-8"))
        except (OSError, ValueError):
            return None

    def record(self, slug: str) -> LessonRecord | None:
        if slug != slugify(slug):
            return None
        folder = self.root / slug
        try:
            record = LessonRecord.model_validate_json((folder / "work" / _RECORD).read_text("utf-8"))
        except (OSError, ValueError):
            return None
        return record if (folder / "index.html").exists() else None

    def records(self, map_slug: str, cmap: ChangeMap) -> dict[str, LessonRecord]:
        """Area id to its lesson, for the areas that have one."""
        found = {a.id: self.record(lesson_slug(map_slug, a.key)) for a in cmap.areas if a.key}
        return {area: r for area, r in found.items() if r is not None}

    def save_record(self, record: LessonRecord) -> None:
        folder = self.root / lesson_slug(record.map, record.key) / "work"
        (folder / _RECORD).write_text(record.model_dump_json(indent=2), encoding="utf-8")
        self.write_marks(record.map)

    def last_build(self, slug: str) -> str:
        with closing(open_learner()) as learner:
            row = learner.execute(
                "SELECT build_id FROM builds WHERE project_id = ? AND lesson_slug = ? "
                "ORDER BY built_at DESC LIMIT 1",
                (self.project, slug),
            ).fetchone()
        return str(row[0])

    def _ended_builds(self) -> set[str]:
        with closing(open_learner()) as learner:
            rows = learner.execute(
                "SELECT DISTINCT build FROM events WHERE kind = 'session_end' AND project_id = ?",
                (self.project,),
            ).fetchall()
        return {str(r[0]) for r in rows}

    def marks(self, map_slug: str) -> dict[str, Mark]:
        cmap = self.read_map(map_slug)
        records = self.records(map_slug, cmap) if cmap else {}
        ended = self._ended_builds() if records else set[str]()
        return {
            area: Mark(
                slug=lesson_slug(map_slug, r.key), steps=r.steps, finished=not ended.isdisjoint(r.builds)
            )
            for area, r in records.items()
        }

    def write_marks(self, map_slug: str) -> None:
        """The marks as a script beside the map's page, for when it is opened from disk."""
        data = {"map": map_slug, "marks": {a: m.model_dump() for a, m in self.marks(map_slug).items()}}
        text = "window.EXPLAIN_LESSONS = " + json.dumps(data) + ";\n"
        (self.root / map_slug / MARKS_FILE).write_text(text, encoding="utf-8")

    def refresh(self, lesson_slugs: Iterable[str]) -> None:
        """Rewrite the marks of each map these lessons belong to: something about them was just learned."""
        for map_slug in {r.map for slug in set(lesson_slugs) if (r := self.record(slug)) is not None}:
            if self.read_map(map_slug) is not None:
                self.write_marks(map_slug)
