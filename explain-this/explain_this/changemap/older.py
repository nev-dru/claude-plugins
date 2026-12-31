"""Maps drawn by a version that could not open lessons yet. They say neither which range gives git their
change again nor which code each area holds. Both are worked out here, so that no such map has to be drawn
again."""

import re
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

from explain_this.adapters.code import CodeAdapter
from explain_this.adapters.git import EMPTY_TREE, parent, resolve_changes, span
from explain_this.changemap.files import changed_files
from explain_this.changemap.lessons import area_key
from explain_this.changemap.model import ChangeMap, FileRow
from explain_this.changemap.page import build_page
from explain_this.pipeline.concepts import change_units
from explain_this.pipeline.intake import UNCOMMITTED
from explain_this.store.db import open_store

_FOLDER = re.compile(r"map-([0-9a-f]{7})-([0-9a-f]{7})")  # as `map` names it: what the change is from and to


class OlderMapError(RuntimeError):
    def __init__(self) -> None:
        super().__init__(
            "An older version drew this map, and the change it shows can no longer be told for certain. Draw "
            "it again with explain-this map: finished areas are cached."
        )


def _base(repo: Path, slug: str, cmap: ChangeMap) -> str:
    """The commit the change is compared with. Never read from the range the reader typed, which the map does
    hold: a name such as `main` in it may stand for another commit by now."""
    if cmap.change.startswith(f"commit {cmap.head}"):
        return parent(repo, cmap.head) or EMPTY_TREE
    named = _FOLDER.fullmatch(slug)
    if named is None or named[2] != cmap.head:
        raise OlderMapError
    return named[1]


def with_range(repo: Path, slug: str, cmap: ChangeMap) -> ChangeMap:
    if "rev_range" in cmap.model_fields_set or cmap.change == UNCOMMITTED:
        return cmap
    try:
        found = span(resolve_changes(repo, f"{_base(repo, slug, cmap)}..{cmap.head}"))
    except OlderMapError:
        raise
    except RuntimeError as exc:  # git no longer has one of the commits
        raise OlderMapError from exc
    return cmap.model_copy(update={"rev_range": found})


def _sizes(rows: Iterable[FileRow]) -> set[tuple[str, str, int, int]]:
    return {(r.path, r.status, r.added, r.removed) for r in rows}


def with_keys(repo: Path, store: Path, slug: str, cmap: ChangeMap) -> ChangeMap:
    """The map `with_range` returned, each area with the key of its code, and kept so. This reads the change
    into the index. Uncommitted changes have no commit to name them, so theirs must still have the size the
    map gives: an edit that leaves every file's count of lines alone goes unnoticed."""
    if all("key" in a.model_fields_set for a in cmap.areas):
        return cmap
    with closing(open_store(store)) as conn:
        report = CodeAdapter(repo, cmap.rev_range).load(str(repo), conn)
        units = change_units(conn)
    now = changed_files(resolve_changes(repo, cmap.rev_range), report)
    if _sizes(now.rows) != _sizes(f for a in cmap.areas for f in a.files):
        raise OlderMapError
    areas = [a.model_copy(update={"key": area_key(units, {f.path for f in a.files})}) for a in cmap.areas]
    keyed = cmap.model_copy(update={"areas": areas})
    build_page(repo, slug, keyed)
    return keyed
