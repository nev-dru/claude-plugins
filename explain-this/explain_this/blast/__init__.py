"""Blast radius: what a change reaches outside itself, worked out from the code index and the two sides of
the changed files. No model call and no network: it reads the store and git, and nothing else."""

import sqlite3

from explain_this.adapters.git import ChangeSet
from explain_this.blast.blind import notes
from explain_this.blast.changed import changed_symbols
from explain_this.blast.files import sides
from explain_this.blast.index import open_view
from explain_this.blast.model import BlastRadius
from explain_this.blast.reach import (
    outside_files,
    reach_of,
    signatures,
    still_named,
    test_reach,
    tested,
    untested,
)
from explain_this.blast.signals import environment, flags, migrations
from explain_this.blast.surface import dependencies, lock_files, settings

__all__ = ["BlastRadius", "analyze"]


def analyze(conn: sqlite3.Connection, cs: ChangeSet, skipped: list[tuple[str, str]]) -> BlastRadius:
    """`conn` holds the index of `cs` (the code adapter loaded this change into it); `skipped` are the
    changed files that adapter did not read."""
    view = open_view(conn, cs)
    files = sides(cs)
    changed, removed = changed_symbols(view.catalog, files, view.touched)
    reach = test_reach(conn, view.catalog)
    reaches = [reach_of(view, c, tested(c.node, c.own, reach)) for c in changed]
    depends, bad_manifests = dependencies(files)
    configured, bad_settings = settings(files, view.touched)
    unreached = untested(reaches)
    return BlastRadius(
        base=cs.base,
        head=cs.head,
        files_changed=len(view.touched.paths),
        changed=reaches,
        removed=still_named(conn, removed),
        outside_certain=outside_files(reaches, possible=False),
        outside_possible=outside_files(reaches, possible=True),
        signatures=signatures(view, changed),
        dependencies=depends,
        lock_files=lock_files(files),
        settings=configured,
        environment=environment(files),
        migrations=migrations(files),
        flags=flags(files),
        untested=unreached,
        cannot_see=notes(
            view,
            files,
            skipped,
            [*bad_manifests, *bad_settings],
            [*unreached.possibly_reached, *unreached.not_reached],
        ),
    )
