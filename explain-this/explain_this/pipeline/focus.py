"""One area of a change map as the pipeline sees it: the changed code its lesson is limited to, and the
ideas earlier lessons on the same map taught, which this one may build on instead of teaching again."""

import hashlib
from collections.abc import Collection, Iterable
from dataclasses import dataclass

from explain_this.models import Concept
from explain_this.pipeline.concepts import Unit

EDITED = (
    "The files of this area were edited after the map was drawn. Draw the map again with explain-this map."
)


def fingerprint(units: Iterable[Unit], paths: Collection[str]) -> str:
    """Stands for these files and their changed code. The code itself is part of it: a definition's id
    holds only its name and line, which an edit may leave alone."""
    mine = sorted(f"{u.key}\n{u.text}" for u in units if u.path in paths)
    return hashlib.sha256("\n\0".join([*sorted(paths), *mine]).encode()).hexdigest()[:8]


@dataclass(frozen=True)
class EarlierLesson:
    slug: str
    title: str  # the title of the area it is about
    concepts: list[Concept]


@dataclass(frozen=True)
class Focus:
    map_slug: str
    area_id: str
    key: str  # the `fingerprint` of its changed code when its lesson was asked for
    title: str
    paths: frozenset[str]
    units: list[Unit]
    earlier: list[EarlierLesson]

    def taught(self) -> list[Concept]:
        """Every idea already taught, once. Their own prerequisites are met: only this lesson is ordered."""
        found: dict[str, Concept] = {}
        for lesson in self.earlier:
            for c in lesson.concepts:
                found.setdefault(c.id, c.model_copy(update={"prerequisites": []}))
        return list(found.values())

    def taught_by(self) -> dict[str, EarlierLesson]:
        """The lesson that taught each idea first."""
        found: dict[str, EarlierLesson] = {}
        for lesson in self.earlier:
            for c in lesson.concepts:
                found.setdefault(c.id, lesson)
        return found
