"""Everything a change map needs that costs no model call: the index of the change, its blast radius, the
files it touches and what each area's call may be shown. Done once, before the reader is asked to go on,
so the cost shown to them is worked out from the real requests."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from explain_this.adapters.code import MAX_BYTES, CodeAdapter, skip_reason
from explain_this.adapters.git import ChangeSet, commits, read_file, resolve_changes, tracked_files
from explain_this.adapters.roles import file_role
from explain_this.adapters.secrets import is_secret_like
from explain_this.blast import BlastRadius, analyze
from explain_this.changemap.digest import Gap, gaps
from explain_this.changemap.facts import Facts, Links, area_facts, read_links
from explain_this.changemap.files import Changed, changed_files
from explain_this.changemap.group import Grouped, area_limit, request
from explain_this.changemap.inputs import AreaInput, Material, area_input
from explain_this.changemap.lessons import area_key
from explain_this.changemap.model import FileRow
from explain_this.config import MapConfig
from explain_this.pipeline.concepts import Unit, change_units

_DOCUMENTS = 200  # unchanged documents searched for passages that name an area's files


@dataclass(frozen=True)
class Prepared:
    repo: Path
    cs: ChangeSet
    change: str  # one line: what is being explained
    changed: Changed
    blast: BlastRadius
    links: Links
    material: Material
    group_request: str
    limit: int  # the most areas this change may be sorted into


@dataclass(frozen=True)
class AreaJob:
    """One area before its call: its files, the facts code found, and the request (None when the area
    holds nothing that can be quoted, such as lock files only)."""

    id: str
    title: str
    rows: list[FileRow]
    facts: Facts
    inp: AreaInput | None
    key: str


def _by_path[T: (Unit, Gap)](units: list[T]) -> dict[str, list[T]]:
    out: dict[str, list[T]] = {}
    for u in units:
        out.setdefault(u.path, []).append(u)
    return out


def _documents(cs: ChangeSet) -> dict[str, str]:
    """Documents the change leaves alone: where a plan or spec written earlier may say why."""
    touched = {*cs.changed, *cs.deleted}
    out: dict[str, str] = {}
    for path in tracked_files(cs.repo, cs.head):
        if len(out) >= _DOCUMENTS:
            break
        if path in touched or file_role(path) != "docs" or is_secret_like(path):
            continue
        data = read_file(cs.repo, path, cs.head)
        if data is not None and skip_reason(data, MAX_BYTES) is None:
            out[path] = data.decode("utf-8")
    return out


def prepare(
    conn: sqlite3.Connection, repo: Path, rev_range: str | None, cfg: MapConfig, change: str, session: str
) -> Prepared:
    report = CodeAdapter(repo, rev_range).load(str(repo), conn)
    cs = resolve_changes(repo, rev_range)
    blast = analyze(conn, cs, report.skipped)
    changed = changed_files(cs, report)
    log = commits(cs)
    limit = area_limit(len(changed.rows), cfg.max_areas)
    units = change_units(conn)
    material = Material(
        change=change,
        units=_by_path(units),
        gaps=_by_path(gaps(conn, units)),
        commits=log,
        documents=_documents(cs),
        session=session,
        budget=cfg.area_budget_tokens,
    )
    group_request = request(change, changed.rows, log, blast, limit)
    return Prepared(repo, cs, change, changed, blast, read_links(conn), material, group_request, limit)


def area_jobs(p: Prepared, grouped: Grouped) -> list[AreaJob]:
    rows = {r.path: r for r in p.changed.rows}
    area_of = {path: title for title, paths in grouped.areas for path in paths}
    jobs: list[AreaJob] = []
    for i, (title, paths) in enumerate(grouped.areas, 1):
        mine = [rows[path] for path in paths]
        others = {path: other for path, other in area_of.items() if other != title}
        facts = area_facts(p.blast, p.links, [(r.path, r.role) for r in mine], others)
        inp = area_input(p.material, title, mine, facts.lines())
        key = area_key(p.material.all_units(), paths)
        jobs.append(AreaJob(f"a{i}", title, inp.rows, facts, inp if inp.units else None, key))
    return jobs
