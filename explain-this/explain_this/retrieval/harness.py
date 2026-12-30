"""Retrieval fixtures → recall@k, in-budget recall, MRR, tokens."""

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from explain_this.retrieval import StepQuery, select_units


@dataclass(frozen=True)
class Fixture:
    id: str
    repo: str
    goal: str
    targets: list[str]
    gold: list[str]
    type: Literal["lookup", "multihop", "overview"]


def load_fixtures(path: Path) -> list[Fixture]:
    return [Fixture(**json.loads(line)) for line in path.read_text().splitlines() if line.strip()]


def resolve(conn: sqlite3.Connection, ref: str) -> str | None:
    if ref.endswith("@hunk"):
        row = conn.execute(
            "SELECT key FROM nodes WHERE kind = 'hunk' AND path = ? ORDER BY start_line LIMIT 1",
            (ref.removesuffix("@hunk"),),
        ).fetchone()
    else:
        pattern = ref.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "@%"
        row = conn.execute(
            "SELECT key FROM nodes WHERE key LIKE ? ESCAPE '\\' ORDER BY key LIMIT 1", (pattern,)
        ).fetchone()
    return None if row is None else str(row[0])


def _resolve_all(conn: sqlite3.Connection, refs: list[str]) -> list[str]:
    return [key for key in (resolve(conn, ref) for ref in refs) if key is not None]


def _first_hit(ranked: list[str], gold: set[str]) -> int | None:
    return next((i for i, key in enumerate(ranked, 1) if key in gold), None)


def _score(conn: sqlite3.Connection, f: Fixture, k: int, budget: int) -> dict[str, float]:
    targets = _resolve_all(conn, f.targets)
    gold = set(_resolve_all(conn, f.gold))
    sel = select_units(conn, StepQuery(step_id=f.id, goal=f.goal, target_keys=targets), budget_tokens=budget)
    ranked = [key for key in sel.ranked_keys if key not in targets]
    picked = {p.key for p in sel.items}
    first_hit = _first_hit(ranked, gold)
    n_gold = len(f.gold)
    return {
        "recall_at_k": len(gold & set(ranked[:k])) / n_gold,
        "recall_in_budget": len(gold & picked) / n_gold,
        "mrr": 1.0 / first_hit if first_hit else 0.0,
        "mean_tokens": float(sel.tokens),
    }


def evaluate(
    conns: dict[str, sqlite3.Connection], fixtures: list[Fixture], k: int = 10, budget: int = 6000
) -> dict[str, dict[str, float]]:
    groups: dict[str, list[dict[str, float]]] = defaultdict(list)
    for f in fixtures:
        scores = _score(conns[f.repo], f, k, budget)
        groups[f.type].append(scores)
        groups["all"].append(scores)
    out: dict[str, dict[str, float]] = {}
    for name, rows in groups.items():
        out[name] = {m: sum(r[m] for r in rows) / len(rows) for m in rows[0]}
        out[name]["n"] = float(len(rows))
    return out
