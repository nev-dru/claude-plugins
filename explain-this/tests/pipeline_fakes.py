"""The py_shop fixture change (c1 → c2: a capped discount wired into checkout) and canned model answers
written against its real units. Every quote here appears exactly once in its unit."""

import json
import re
import sqlite3
from collections.abc import Callable
from pathlib import Path

from explain_this.adapters.code import CodeAdapter
from explain_this.config import STAGES
from explain_this.llm import Ask
from explain_this.models import Step
from explain_this.paths import store_path
from explain_this.store.db import open_store
from tests.model_fakes import ScriptedAsker
from tests.repo_builder import build_repo

APPLY = "shop/pricing.py::apply_discount@"
TOTAL = "shop/pricing.py::discounted_total@"
CHECKOUT = "shop/checkout.py::checkout@"
RAISE = 'raise ValueError("discount out of range")'
DEF_CHECKOUT = "def checkout(cart: Cart, discount_percent: int = 0) -> int:"
CALL_TOTAL = "return discounted_total(cart, discount_percent)"
GLOSSARY = json.dumps(
    {"terms": [{"term": "cents", "definition": "Hundredths of a currency unit.", "citations": []}]}
)
NO_FLAGS = '{"flags": []}'  # the novice pass finds nothing


def py_shop(tmp_path: Path) -> tuple[Path, Path, sqlite3.Connection]:
    repo = build_repo("py_shop", tmp_path)
    sp = store_path(repo)
    conn = open_store(sp)
    CodeAdapter(repo).load(str(repo), conn)
    return repo, sp, conn


def key(conn: sqlite3.Connection, prefix: str) -> str:
    row = conn.execute(
        "SELECT key FROM nodes WHERE key LIKE ? ORDER BY key LIMIT 1", (prefix + "%",)
    ).fetchone()
    assert row is not None, prefix
    return str(row[0])


def cite(conn: sqlite3.Connection, prefix: str, quote: str) -> dict[str, str]:
    return {"unit_id": key(conn, prefix), "quote": quote}


def concepts_json(conn: sqlite3.Connection) -> str:
    return json.dumps(
        {
            "concepts": [
                {
                    "id": "discount_rule",
                    "name": "Discount rule",
                    "kind": "fact",
                    "definition": (
                        "A discount is a percentage from 0 to 50; anything outside that raises ValueError."
                    ),
                    "surface_terms": ["apply_discount", "discount rule"],
                    "citations": [cite(conn, APPLY, RAISE)],
                    "prerequisites": [],
                },
                {
                    "id": "discounted_checkout",
                    "name": "Discounted checkout",
                    "kind": "procedure",
                    "definition": "Checkout takes a discount percent and charges the discounted subtotal.",
                    "surface_terms": ["discount_percent", "discounted_total"],
                    "citations": [cite(conn, CHECKOUT, CALL_TOTAL)],
                    "prerequisites": [
                        {"concept_id": "discount_rule", "origin": "inferred", "confidence": 0.9}
                    ],
                },
            ]
        }
    )


APPLY_IF = "if percent < 0 or percent > MAX_DISCOUNT_PERCENT:"
APPLY_RETURN = "return total_cents - (total_cents * percent) // 100"


def step1_draft(conn: sqlite3.Connection) -> dict[str, object]:
    return {
        "title": "The discount rule",
        "subgoal_label": "know which discounts are allowed",
        "segments": [
            {
                "text": "The new pricing code checks every percent against a fifty percent cap.",
                "target": [cite(conn, APPLY, APPLY_IF)],
            },
            {
                "text": "A percent outside that range raises an error instead of being clamped.",
                "target": [cite(conn, APPLY, RAISE)],
            },
            {
                "text": "Otherwise the discount comes off the total in whole cents.",
                "target": [cite(conn, APPLY, APPLY_RETURN)],
            },
        ],
        "key_terms": ["MAX_DISCOUNT_PERCENT", "ValueError"],
        "claims": [
            {
                "text": "A percent above 50 raises ValueError.",
                "citations": [cite(conn, APPLY, RAISE)],
                "confidence": "checked_against_source",
            }
        ],
        "summary": "Discounts must be between 0 and 50 percent.",
    }


def step2_draft(conn: sqlite3.Connection) -> dict[str, object]:
    return {
        "title": "Discounts at checkout",
        "subgoal_label": "follow a discount through checkout",
        "segments": [
            {
                "text": (
                    "Now that you know the discount rule, see that checkout takes a discount_percent "
                    "defaulting to zero."
                ),
                "target": [cite(conn, CHECKOUT, DEF_CHECKOUT)],
            },
            {
                "text": (
                    "It passes the cart and that percent to discounted_total instead of returning the "
                    "plain subtotal."
                ),
                "target": [cite(conn, CHECKOUT, CALL_TOTAL)],
            },
        ],
        "key_terms": ["discount_percent", "discounted_total"],
        "claims": [
            {
                "text": "Callers that pass no discount pay the full subtotal.",
                "citations": [cite(conn, CHECKOUT, DEF_CHECKOUT)],
                "confidence": "inferred",
            }
        ],
        "summary": "Checkout now charges the discounted subtotal.",
    }


def steps_for(conn: sqlite3.Connection) -> list[Step]:
    return [
        Step.model_validate({**step1_draft(conn), "id": "s1", "introduces": ["discount_rule"], "uses": []}),
        Step.model_validate(
            {
                **step2_draft(conn),
                "id": "s2",
                "introduces": ["discounted_checkout"],
                "uses": ["discount_rule"],
            }
        ),
    ]


def overview_draft(conn: sqlite3.Connection) -> dict[str, object]:
    return {
        "title": "The big picture",
        "subgoal_label": "see the whole change before the details",
        "segments": [
            {
                "text": "This change adds a capped percentage discount to a small shop's pricing code.",
                "target": [cite(conn, APPLY, APPLY_IF)],
            },
            {
                "text": "Checkout then passes the discount through, so the total a customer pays changes.",
                "target": [cite(conn, CHECKOUT, CALL_TOTAL)],
            },
            {
                "text": "First you'll see the discount rule, then how checkout uses it.",
                "target": [cite(conn, APPLY, APPLY_IF)],
            },
        ],
        "key_terms": ["discount", "checkout"],
        "claims": [],
        "summary": "A capped discount, applied at checkout.",
    }


def review_reply(ask: Ask, verdict: str = "supported") -> str:
    labels = re.findall(r"^((?:sentence|claim) \d+):", ask.user, re.MULTILINE)
    return json.dumps({"items": [{"item": label, "verdict": verdict, "note": "checked"} for label in labels]})


MC_CHECK = (
    "import os\nfrom shop.pricing import apply_discount\n"
    "try:\n    apply_discount(1000, 60)\n    got = 'b'\nexcept ValueError:\n    got = 'a'\n"
    "assert got == os.environ['EXPLAIN_ANSWER'], got\n"
)
TRACE_CHECK = (
    "import os\nfrom shop.pricing import apply_discount\n"
    "assert str(apply_discount(1000, 10)) == os.environ['EXPLAIN_ANSWER']\n"
)


def questions_json(conn: sqlite3.Connection, *, wrong_trace_key: bool = False) -> str:
    choices = [
        {"id": "a", "text": "It raises ValueError"},
        {
            "id": "b",
            "text": "It charges 40 percent of the total",
            "why_wrong": "60 is above the 50 percent cap.",
        },
        {
            "id": "c",
            "text": "It clamps the discount to 50 percent",
            "why_wrong": "Nothing clamps; out of range raises.",
        },
    ]
    return json.dumps(
        {
            "title": "Discounts at checkout",
            "overview": "how checkout now takes a capped percentage discount",
            "summary": [
                "Discounts are capped at 50 percent.",
                "Checkout passes discount_percent to discounted_total.",
            ],
            "pre_questions": [
                {
                    "id": "p1",
                    "type": "predict",
                    "format": "multiple_choice",
                    "prompt": "What should a 60 percent discount do?",
                    "concepts": ["discount_rule"],
                    "choices": choices,
                    "answer_key": "a",
                    "explanation": "Out-of-range discounts raise.",
                    "citations": [cite(conn, APPLY, RAISE)],
                },
            ],
            "questions": [
                {
                    "id": "q1",
                    "type": "what_breaks",
                    "format": "multiple_choice",
                    "prompt": "What does apply_discount(1000, 60) do?",
                    "concepts": ["discount_rule"],
                    "choices": choices,
                    "answer_key": "a",
                    "explanation": "60 is above the cap, so it raises.",
                    "citations": [cite(conn, APPLY, RAISE)],
                    "check": {"language": "python", "code": MC_CHECK},
                },
                {
                    "id": "q2",
                    "type": "trace",
                    "format": "short_answer",
                    "prompt": "What does apply_discount(1000, 10) return?",
                    "concepts": ["discount_rule"],
                    "answer_key": "1000" if wrong_trace_key else "900",
                    "accepted": [],
                    "explanation": "Ten percent of 1000 cents is 100, taken off the total.",
                    "citations": [cite(conn, APPLY, APPLY_RETURN)],
                    "check": {"language": "python", "code": TRACE_CHECK},
                },
                {
                    "id": "q3",
                    "type": "purpose",
                    "format": "flashcard",
                    "prompt": "Why does discount_percent default to 0?",
                    "concepts": ["discounted_checkout"],
                    "answer_key": "So existing callers keep working and pay the full subtotal.",
                    "checklist": ["existing callers keep working", "no discount means the full subtotal"],
                    "explanation": "The default keeps the old call shape valid.",
                    "citations": [cite(conn, CHECKOUT, DEF_CHECKOUT)],
                },
            ],
        }
    )


def route(conn: sqlite3.Connection, *, wrong_trace_key: bool = False) -> Callable[[Ask], str]:
    """Answers every stage for the py_shop change. Replies are built now, on this thread: SQLite
    connections can't be shared with the workflow's worker threads."""
    replies = {
        "concept_map": concepts_json(conn),
        "s1": json.dumps(step1_draft(conn)),
        "s2": json.dumps(step2_draft(conn)),
        "questions": questions_json(conn, wrong_trace_key=wrong_trace_key),
        "big_picture": json.dumps(overview_draft(conn)),
    }

    def reply(ask: Ask) -> str:
        if ask.stage == "write_step":
            return replies["s1" if "Step s1:" in ask.user else "s2"]
        if ask.stage == "review":
            return review_reply(ask)
        if ask.stage == "novice":
            return NO_FLAGS
        if ask.stage == "big_picture":
            return replies["big_picture"]
        if ask.stage == "glossary":
            return GLOSSARY
        return replies[ask.stage]

    return reply


def scripted(conn: sqlite3.Connection, **kw: bool) -> ScriptedAsker:
    router = route(conn, **kw)
    return ScriptedAsker({stage: [router] for stage in STAGES})
