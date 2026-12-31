import sqlite3
from pathlib import Path

from explain_this.adapters.code import CodeAdapter
from explain_this.retrieval.harness import evaluate, load_fixtures, resolve
from explain_this.store.db import open_store
from tests.repo_builder import build_repo


def test_harness_reports_metrics_per_type(tmp_path: Path) -> None:
    fixtures = load_fixtures(Path("tests/fixtures/retrieval.jsonl"))
    assert len(fixtures) == 12
    conns: dict[str, sqlite3.Connection] = {}
    for name in sorted({f.repo for f in fixtures}):
        repo = build_repo(name, tmp_path)
        conn = open_store(tmp_path / f"{name}.db")
        CodeAdapter(repo).load(str(repo), conn)
        conns[name] = conn
    assert resolve(conns["py_shop"], "shop/pricing.py::apply_discount") is not None
    assert resolve(conns["py_shop"], "shop/pricing.py@hunk") is not None
    metrics = evaluate(conns, fixtures)
    assert set(metrics) >= {"all", "lookup", "multihop", "overview"}
    for m in metrics.values():
        assert 0.0 <= m["recall_at_k"] <= 1.0 and 0.0 <= m["recall_in_budget"] <= 1.0 and m["n"] >= 1
    assert metrics["all"]["mean_tokens"] <= 6000
