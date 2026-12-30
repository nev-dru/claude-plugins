"""Every file a change touches, once: the ones the index read, with their line counts, and the ones it did
not read, each with the reason. An area is made only of files from the first list."""

import posixpath
from collections import defaultdict
from dataclasses import dataclass

from explain_this.adapters import AdaptReport
from explain_this.adapters.git import ChangeSet, added_files
from explain_this.adapters.roles import file_role
from explain_this.adapters.secrets import SECRET_REASON, is_secret_like
from explain_this.blast.surface import LOCK_FILES
from explain_this.changemap.model import FileRow, NotRead, Sent, Status, Totals

_UNREADABLE = "no changed line could be read"


@dataclass(frozen=True)
class Changed:
    rows: list[FileRow]  # read by the index, in path order
    not_read: list[NotRead]
    totals: Totals

    def paths(self) -> list[str]:
        return [r.path for r in self.rows]


def is_lock_file(path: str) -> bool:
    return posixpath.basename(path) in LOCK_FILES


def first_sent(path: str) -> Sent:
    """What the model is shown of a file before its area's budget is known: documents as an outline, lock
    files and test data as one line of facts, everything else in full."""
    role = file_role(path)
    if role == "docs":
        return "outline"
    if role == "test data" or is_lock_file(path):
        return "summary"
    return "full"


def _line_counts(cs: ChangeSet) -> tuple[dict[str, int], dict[str, int]]:
    added: dict[str, int] = defaultdict(int)
    removed: dict[str, int] = defaultdict(int)
    for h in cs.hunks:
        added[h.path] += h.new_len
        removed[h.old_path or h.path] += h.old_len
    return added, removed


def _reason(path: str, skipped: dict[str, str]) -> str:
    if is_secret_like(path):
        return SECRET_REASON
    return skipped.get(path, _UNREADABLE)


def changed_files(cs: ChangeSet, report: AdaptReport) -> Changed:
    added, removed = _line_counts(cs)
    new = added_files(cs)
    skipped = dict(reversed(report.skipped))  # the first reason given for a path wins
    rows: list[FileRow] = []
    not_read: list[NotRead] = []
    for path in sorted({*cs.changed, *cs.deleted}):
        if path not in report.files or is_secret_like(path):
            not_read.append(NotRead(path=path, reason=_reason(path, skipped)))
            continue
        status: Status = "deleted" if path in cs.deleted else "added" if path in new else "changed"
        rows.append(
            FileRow(
                path=path,
                role=file_role(path),
                status=status,
                added=added[path],
                removed=removed[path],
                sent=first_sent(path),
            )
        )
    totals = Totals(
        files=len(rows) + len(not_read),
        added=sum(r.added for r in rows),
        removed=sum(r.removed for r in rows),
    )
    return Changed(rows, not_read, totals)
