"""The py_shop fixture change drawn as a map of two areas, and canned answers for a lesson on each. The
second area's code calls the first's, so its lesson can build on what the first one taught."""

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from explain_this.adapters.code import CodeAdapter
from explain_this.changemap.lessons import lesson_slug
from explain_this.cli import main
from explain_this.llm import Ask
from explain_this.paths import store_path
from explain_this.store.db import open_store
from tests import pipeline_fakes
from tests.map_fakes import draw, page_data, page_folder
from tests.model_fakes import answered_by
from tests.pipeline_fakes import APPLY, APPLY_IF, CALL_TOTAL, CHECKOUT, RAISE, cite
from tests.repo_builder import build_repo

PRICING_AREA = "Capped discounts"
CHECKOUT_AREA = "Discounts at checkout"
PRICING_FILES = ["shop/pricing.py", "tests/test_pricing.py"]
CHECKOUT_FILES = ["docs/release notes.md", "old_notes.py", "shop/checkout.py"]


def _areas(conn: sqlite3.Connection) -> dict[str, str]:
    areas = [
        {"title": PRICING_AREA, "files": ["shop/pricing.py", "tests/"]},
        {"title": CHECKOUT_AREA, "files": ["shop/checkout.py", "docs/", "old_notes.py"]},
    ]

    def about(text: str, prefix: str, quote: str) -> str:
        what = [{"text": text, "citations": [cite(conn, prefix, quote)]}]
        why = {"text": "Probably so the shop can run sales.", "source": "guess"}
        return json.dumps({"what": what, "why": why, "after": [], "edit": []})

    return {
        "map_areas": json.dumps({"title": "Cap discounts at checkout", "areas": areas}),
        PRICING_AREA: about("A discount above 50 percent is refused.", APPLY, RAISE),
        CHECKOUT_AREA: about("Checkout charges the discounted subtotal.", CHECKOUT, CALL_TOTAL),
    }


def _big_picture(conn: sqlite3.Connection, prefix: str, quote: str) -> str:
    target = [cite(conn, prefix, quote)]
    texts = ("This area is one part of a larger change.", "You'll see what it does with a discount.")
    draft = {
        "title": "The big picture",
        "subgoal_label": "see the area before the details",
        "segments": [{"text": t, "target": target} for t in texts],
        "key_terms": ["discount"],
        "claims": [],
        "summary": "One part of the discount change.",
    }
    return json.dumps(draft)


def _lessons(conn: sqlite3.Connection) -> dict[str, dict[str, str]]:
    """By area, then stage: what `pipeline_fakes` answers for the whole change, split between the two. The
    second lesson's questions also ask about the first one's idea, so it only builds after that one."""
    rule, at_checkout = json.loads(pipeline_fakes.concepts_json(conn))["concepts"]
    asked: dict[str, Any] = json.loads(pipeline_fakes.questions_json(conn))
    q1, q2, q3 = asked["questions"]
    why_raise = {
        **q3,
        "prompt": "Why does a percent above the cap raise an error?",
        "concepts": ["discount_rule"],
        "answer_key": "So a mistyped discount is noticed instead of charging a wrong total.",
        "checklist": ["the mistake is noticed", "no wrong total is charged"],
        "explanation": "Clamping would hide the mistake.",
        "citations": [cite(conn, APPLY, RAISE)],
    }
    return {
        PRICING_AREA: {
            "concept_map": json.dumps({"concepts": [rule]}),
            "write_step": json.dumps(pipeline_fakes.step1_draft(conn)),
            "big_picture": _big_picture(conn, APPLY, APPLY_IF),
            "questions": json.dumps({**asked, "title": "The discount cap", "questions": [q1, q2, why_raise]}),
        },
        CHECKOUT_AREA: {
            "concept_map": json.dumps({"concepts": [at_checkout]}),
            "write_step": json.dumps(pipeline_fakes.step2_draft(conn)),
            "big_picture": _big_picture(conn, CHECKOUT, CALL_TOTAL),
            "questions": json.dumps(asked),
        },
    }


def two_areas(
    tmp_path: Path, before: Callable[[Path], None] = lambda _: None
) -> tuple[Path, sqlite3.Connection]:
    """The fixture repo with its map drawn into the folder `shop`; `before` runs on the repo first."""
    repo = build_repo("py_shop", tmp_path)
    before(repo)
    conn = open_store(store_path(repo))
    CodeAdapter(repo).load(str(repo), conn)
    replies = _areas(conn)

    def reply(ask: Ask) -> str:
        if ask.stage == "map_areas":
            return replies[ask.stage]
        return replies[PRICING_AREA if f"Title: {PRICING_AREA}" in ask.user else CHECKOUT_AREA]

    code, _ = draw(repo, reply, "--yes")
    assert code == 0
    return repo, conn


def lesson_route(conn: sqlite3.Connection) -> Callable[[Ask], str]:
    """Answers every stage of a lesson on either area."""
    replies = _lessons(conn)

    def reply(ask: Ask) -> str:
        if ask.stage == "review":
            return pipeline_fakes.review_reply(ask)
        if ask.stage == "novice":
            return pipeline_fakes.NO_FLAGS
        if ask.stage == "glossary":
            return pipeline_fakes.GLOSSARY
        area = PRICING_AREA if f"area of the change only: {PRICING_AREA}" in ask.user else CHECKOUT_AREA
        return replies[area][ask.stage]

    return reply


def learn(repo: Path, conn: sqlite3.Connection, area: str, *args: str) -> tuple[int, list[Ask]]:
    """`explain-this run --area` with canned answers. Returns the exit code and what the model was asked."""
    with answered_by(lesson_route(conn)) as asks:
        code = main(["run", "--repo", str(repo), "--no-open", "--map-slug", "shop", "--area", area, *args])
    return code, asks


def lesson_folder(repo: Path, area: str) -> Path:
    """Where the lesson on the area with this id is, or would be."""
    key = next(a["key"] for a in page_data(repo)["areas"] if a["id"] == area)
    return page_folder(repo).parent / lesson_slug("shop", key)


def lesson_data(repo: Path, area: str) -> dict[str, Any]:
    return json.loads((lesson_folder(repo, area) / "work" / "lesson.json").read_text())
