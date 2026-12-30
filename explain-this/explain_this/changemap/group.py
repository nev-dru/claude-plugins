"""Stage `map_areas`: one call names the change and sorts its files into areas, most important first. The
model sees paths, sizes and the names of changed definitions, never file contents. Code then makes the
answer exact: each file the index read ends up in one area, whatever the model left out or named twice."""

import contextlib
import math
from collections import Counter
from dataclasses import dataclass

from explain_this.adapters.git import Commit
from explain_this.blast.model import BlastRadius
from explain_this.changemap.model import AreasOut, FileRow
from explain_this.llm import Caller, repair_request
from explain_this.tokens import estimate

STAGE = "map_areas"
OTHER = "Other changed files"
_FILES_PER_AREA = 4  # a change of n files gets at most ceil(n / 4) areas, up to the configured limit
_NAMES = 6  # changed definitions named beside a file
_COMMITS = 40
_BUDGET = 24_000  # tokens of the request; above it, files are listed without their definitions
_PROBLEM_PATHS = 12


@dataclass(frozen=True)
class Grouped:
    title: str
    areas: list[tuple[str, list[str]]]  # (title, paths), most important first


def area_limit(files: int, limit: int) -> int:
    return max(1, min(limit, math.ceil(files / _FILES_PER_AREA)))


def _definitions(blast: BlastRadius) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for reach in blast.changed:
        out.setdefault(reach.symbol.path, []).append(reach.symbol.name)
    return out


def _file_line(row: FileRow, names: list[str]) -> str:
    line = f"- {row.path}  ({row.role}, {row.status}, +{row.added} -{row.removed})"
    if not names:
        return line
    more = f" and {len(names) - _NAMES} more" if len(names) > _NAMES else ""
    return f"{line}  defines: {', '.join(names[:_NAMES])}{more}"


def request(change: str, rows: list[FileRow], commits: list[Commit], blast: BlastRadius, limit: int) -> str:
    """`change` is one line saying what is explained."""
    names = _definitions(blast)
    log = [f"- {c.sha[:7]} {c.subject}" for c in commits[:_COMMITS]]
    if len(commits) > _COMMITS:
        log.append(f"- and {len(commits) - _COMMITS} more")
    files = [_file_line(r, names.get(r.path, [])) for r in rows]
    if estimate("\n".join(files)) > _BUDGET:
        files = [_file_line(r, []) for r in rows]
    return "\n".join(
        [
            "# The change",
            change.rstrip(),
            *(["Commits, newest first:", *log] if log else []),
            "",
            f"# Changed files ({len(rows)})",
            *files,
            "",
            "# Size",
            f"Return between 1 and {area_limit(len(rows), limit)} areas.",
        ]
    )


def _claims(plan: AreasOut, paths: list[str]) -> tuple[dict[str, int], list[tuple[str, int]], list[str]]:
    """Files named outright (the first area to name one keeps it), folders, and names that are neither."""
    known = set(paths)
    exact: dict[str, int] = {}
    folders: list[tuple[str, int]] = []
    unknown: list[str] = []
    for i, area in enumerate(plan.areas):
        for name in area.files:
            if name.endswith("/"):
                folders.append((name, i))
            elif name in known:
                exact.setdefault(name, i)
            else:
                unknown.append(name)
    return exact, folders, unknown


def _twice(plan: AreasOut) -> list[str]:
    counts = Counter(name for area in plan.areas for name in set(area.files))
    return sorted(name for name, n in counts.items() if n > 1)


def _owner(path: str, exact: dict[str, int], folders: list[tuple[str, int]]) -> int | None:
    if path in exact:
        return exact[path]
    under = [(len(folder), -i) for folder, i in folders if path.startswith(folder)]
    return -max(under)[1] if under else None  # the longest folder; of two alike, the earlier area


def assign(plan: AreasOut, paths: list[str]) -> tuple[list[list[str]], list[str]]:
    """Each area's files in path order, and every changed file that no area took."""
    exact, folders, _ = _claims(plan, paths)
    areas: list[list[str]] = [[] for _ in plan.areas]
    loose: list[str] = []
    for path in paths:
        owner = _owner(path, exact, folders)
        (loose if owner is None else areas[owner]).append(path)
    return areas, loose


def _some(paths: list[str]) -> str:
    more = f" and {len(paths) - _PROBLEM_PATHS} more" if len(paths) > _PROBLEM_PATHS else ""
    return ", ".join(paths[:_PROBLEM_PATHS]) + more


def problems(plan: AreasOut, paths: list[str], limit: int) -> list[str]:
    _, _, unknown = _claims(plan, paths)
    _, loose = assign(plan, paths)
    out: list[str] = []
    if loose:
        out.append(f"{len(loose)} changed file(s) are in no area: {_some(loose)}")
    if unknown:
        out.append(f"not changed files, so they cannot be in an area: {_some(unknown)}")
    if twice := _twice(plan):
        out.append(f"named in more than one area; keep each in one: {_some(twice)}")
    if len(plan.areas) > limit:
        out.append(f"{len(plan.areas)} areas; return at most {limit}")
    return out


def _settle(plan: AreasOut, paths: list[str], limit: int) -> Grouped:
    """What the page shows whatever the answer: areas past the limit and files in no area go to a last
    area made here, an area left without files is dropped, and two areas of one title become one."""
    areas, loose = assign(plan, paths)
    kept: dict[str, list[str]] = {}
    for area, files in zip(plan.areas, areas, strict=True):
        if not files:
            continue
        if area.title in kept:
            kept[area.title] = sorted([*kept[area.title], *files])
        elif len(kept) < limit:
            kept[area.title] = files
        else:
            loose += files
    if loose:
        kept[OTHER] = sorted([*kept.get(OTHER, []), *loose])
    return Grouped(plan.title, list(kept.items()))


def group_files(
    caller: Caller, user: str, paths: list[str], limit: int, give_up: tuple[type[BaseException], ...] = ()
) -> Grouped:
    """`give_up` are the errors that end the repair early (the cost limit): the first answer then stands,
    made exact in code like any other."""
    plan = caller.ask(STAGE, user, AreasOut)
    if found := problems(plan, paths, limit):
        with contextlib.suppress(*give_up):
            plan = caller.ask(
                STAGE, repair_request(user, plan.model_dump_json(), found, "list of areas"), AreasOut
            )
    return _settle(plan, paths, limit)
