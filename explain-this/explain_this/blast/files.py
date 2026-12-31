"""Both sides of each changed file, as text, for the parts of the analysis the index does not hold."""

from dataclasses import dataclass

from explain_this.adapters.code import MAX_BYTES, skip_reason
from explain_this.adapters.git import ChangeSet, read_file
from explain_this.adapters.secrets import is_secret_like


@dataclass(frozen=True)
class Sides:
    path: str
    old: str | None  # None when the change adds the file
    new: str | None  # None when the change deletes it

    def lines(self, new: bool) -> list[str]:
        return ((self.new if new else self.old) or "").split("\n")


def _text(cs: ChangeSet, path: str, rev: str | None) -> str | None:
    data = read_file(cs.repo, path, rev) if rev is not None else None
    if data is None or skip_reason(data, MAX_BYTES):
        return None
    return data.decode("utf-8")


def sides(cs: ChangeSet) -> list[Sides]:
    """Every changed file that may be read: never one that looks like it holds credentials."""
    deleted = set(cs.deleted)
    out: list[Sides] = []
    for path in sorted({*cs.changed, *deleted}):
        if is_secret_like(path):
            continue
        new = None if path in deleted else _text(cs, path, cs.head)
        out.append(Sides(path, _text(cs, path, cs.base), new))
    return out
