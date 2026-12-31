"""A known-good lesson over the py_shop fixture change, built against a real store."""

import sqlite3
from pathlib import Path

from explain_this.adapters.code import CodeAdapter
from explain_this.store.db import open_store
from tests.repo_builder import build_repo


def _unit(conn: sqlite3.Connection, prefix: str) -> tuple[str, str]:
    row = conn.execute(
        "SELECT key, body FROM nodes WHERE key LIKE ? ORDER BY key LIMIT 1", (prefix + "%",)
    ).fetchone()
    assert row is not None, prefix
    return str(row["key"]), str(row["body"])


def make_store_and_lesson(
    tmp_path: Path,
) -> tuple[Path, sqlite3.Connection, dict[str, object], dict[str, object]]:
    repo = build_repo("py_shop", tmp_path)
    conn = open_store(tmp_path / "store.db")
    CodeAdapter(repo).load(str(repo), conn)
    apply_key, _ = _unit(conn, "shop/pricing.py::apply_discount@")
    head = str(conn.execute("SELECT value FROM meta WHERE key = 'indexed_commit'").fetchone()[0])
    checkout_key, _ = _unit(conn, "shop/checkout.py::checkout@")
    test_key, _ = _unit(conn, "tests/test_pricing.py::test_discount_out_of_range@")

    def cite(key: str, quote: str) -> dict[str, str]:
        return {"unit_id": key, "quote": quote}

    concepts: dict[str, object] = {
        "concepts": [
            {
                "id": "discount_rule",
                "name": "Discount rule",
                "kind": "concept",
                "definition": "A percentage taken off a total, limited to 0-50%.",
                "surface_terms": ["apply discount", "apply_discount"],
                "citations": [cite(apply_key, "def apply_discount(total_cents: int, percent: int) -> int:")],
                "prerequisites": [],
            },
            {
                "id": "checkout_discount",
                "name": "Checkout discount",
                "kind": "procedure",
                "definition": "Checkout passes a discount percent through to the discount rule.",
                "surface_terms": ["discount percent", "discount_percent"],
                "citations": [
                    cite(checkout_key, "def checkout(cart: Cart, discount_percent: int = 0) -> int:")
                ],
                "prerequisites": [{"concept_id": "discount_rule", "origin": "parsed", "confidence": 1.0}],
            },
        ]
    }
    lesson: dict[str, object] = {
        "meta": {
            "title": "Adding discounts to checkout",
            "source_type": "code",
            "sources": [{"path": "shop/pricing.py", "rev": head[:12]}],
            "created": "2026-10-11",
            "goal": "review before merge",
            "familiarity": "somewhat",
            "minutes": 4,
        },
        "overview": {
            "summary": "How a discount rule is added and wired into checkout.",
            "step_titles": ["The discount rule", "Wiring it into checkout"],
        },
        "known_concepts": [],
        "pre_questions": [],
        "steps": [
            {
                "id": "s1",
                "title": "The discount rule",
                "subgoal_label": "limit and apply a percentage",
                "introduces": ["discount_rule"],
                "uses": [],
                "segments": [
                    {
                        "text": "Apply discount rejects anything outside zero to fifty percent.",
                        "target": [cite(apply_key, "if percent < 0 or percent > MAX_DISCOUNT_PERCENT:")],
                    }
                ],
                "key_terms": ["apply_discount", "MAX_DISCOUNT_PERCENT"],
                "claims": [
                    {
                        "text": "Percentages above 50 raise ValueError.",
                        "citations": [cite(apply_key, 'raise ValueError("discount out of range")')],
                        "confidence": "checked_against_source",
                    }
                ],
                "summary": "apply_discount validates 0-50% and subtracts the percentage.",
            },
            {
                "id": "s2",
                "title": "Wiring it into checkout",
                "subgoal_label": "pass the percent through",
                "introduces": ["checkout_discount"],
                "uses": ["discount_rule"],
                "segments": [
                    {
                        "text": "Now that you know apply discount, checkout takes a discount percent.",
                        "target": [cite(checkout_key, "discount_percent: int = 0")],
                    }
                ],
                "key_terms": ["discount_percent"],
                "claims": [
                    {
                        "text": "The default discount percent is zero, so old callers keep working.",
                        "citations": [cite(checkout_key, "discount_percent: int = 0")],
                        "confidence": "checked_against_source",
                    }
                ],
                "summary": "checkout gained an optional discount_percent parameter.",
            },
        ],
        "questions": [
            {
                "id": "q1",
                "type": "what_breaks",
                "format": "multiple_choice",
                "prompt": "What happens if checkout is called with a 60 percent discount?",
                "concepts": ["discount_rule", "checkout_discount"],
                "choices": [
                    {"id": "a", "text": "ValueError is raised"},
                    {
                        "id": "b",
                        "text": "The total is reduced by 60%",
                        "why_wrong": "60 exceeds the 50% cap.",
                    },
                    {
                        "id": "c",
                        "text": "The discount is clamped to 50%",
                        "why_wrong": "There is no clamping; out-of-range raises.",
                    },
                ],
                "answer_key": "a",
                "explanation": "apply_discount raises for percentages above 50.",
                "citations": [
                    cite(apply_key, 'raise ValueError("discount out of range")'),
                    cite(test_key, "apply_discount(1000, 60)"),
                ],
            },
        ],
        "open_questions": [],
        "summary": [
            "Discounts are capped at 50%.",
            "checkout passes the percent through with a default of 0.",
        ],
    }
    return repo, conn, lesson, concepts
