"""Source adapters: each turns a source into citable nodes and edges in store.db."""

import sqlite3
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class AdaptReport:
    source: str
    head: str
    base: str | None
    files: dict[str, int] = field(default_factory=dict[str, int])  # path → tier
    hunks: list[str] = field(default_factory=list[str])  # hunk node keys
    skipped: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])  # (path, reason)
    hints: set[str] = field(default_factory=set[str])  # setup commands to run
    nodes: int = 0
    edges: int = 0
    signature_changed: list[str] = field(default_factory=list[str])  # symbol keys

    def summary(self) -> str:
        lines = [
            f"head {self.head} base {self.base or '(empty tree)'}",
            f"files {len(self.files)} hunks {len(self.hunks)} nodes {self.nodes} edges {self.edges}",
        ]
        lines += [f"skipped {p}: {why}" for p, why in self.skipped]
        lines += [f"hint: {h}" for h in sorted(self.hints)]
        return "\n".join(lines)


class Adapter(Protocol):
    kind: str

    def load(self, source: str, store: sqlite3.Connection) -> AdaptReport: ...
