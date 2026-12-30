"""Print retrieval metrics on the fixture suite: `make retrieval-report`."""

import argparse
import json
import sqlite3
import tempfile
from pathlib import Path

from explain_this.adapters.code import CodeAdapter
from explain_this.retrieval.harness import evaluate, load_fixtures
from explain_this.store.db import open_store
from tests.repo_builder import build_repo


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixtures", default="tests/fixtures/retrieval.jsonl")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--budget", type=int, default=6000)
    args = ap.parse_args()
    fixtures = load_fixtures(Path(args.fixtures))
    with tempfile.TemporaryDirectory() as tmp:
        conns: dict[str, sqlite3.Connection] = {}
        for name in sorted({f.repo for f in fixtures}):
            repo = build_repo(name, Path(tmp))
            conn = open_store(Path(tmp) / f"{name}.db")
            CodeAdapter(repo).load(str(repo), conn)
            conns[name] = conn
        metrics = evaluate(conns, fixtures, k=args.k, budget=args.budget)
    for group, m in sorted(metrics.items()):
        print(
            f"{group:9} n={int(m['n']):2}  recall@{args.k}={m['recall_at_k']:.2f}  "
            f"in-budget={m['recall_in_budget']:.2f}  mrr={m['mrr']:.2f}  tokens={m['mean_tokens']:.0f}"
        )
    Path("retrieval-report.json").write_text(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
