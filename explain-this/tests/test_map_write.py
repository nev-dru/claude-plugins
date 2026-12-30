"""An area's sentences (stage `map_area`). Intent: each area shows "why, with
its source (commit message with its body, code comment, plan or spec in the repo, or reasons passed in by
the AI session) or marked as a guess" and "where to edit by hand, as file and line"; the model "writes
sentences, held to the existing citation checks"."""

import json
import sqlite3
from pathlib import Path

import pytest

from explain_this.changemap.inputs import AreaInput
from explain_this.changemap.model import EditPoint, Place, Sentence, Source, Why
from explain_this.changemap.write import UnwrittenError, Written, write_area
from explain_this.config import PipelineConfig
from explain_this.llm import Caller
from explain_this.paths import store_path
from tests import map_fakes
from tests.map_fakes import (
    CHECKOUT,
    SESSION_WORDS,
    SETTINGS,
    checkout_area,
    commit_id,
    key,
    map_shop,
    prepared,
)
from tests.model_fakes import ScriptedAsker

IN_SESSION = "the session that wrote this change, in its own words (not checked against the code)"


def checkout(tmp_path: Path, session: str = "") -> tuple[Path, sqlite3.Connection, AreaInput]:
    repo, conn = map_shop(tmp_path)
    job, _ = map_fakes.jobs(prepared(repo, conn, session))
    assert job.inp is not None
    return repo, conn, job.inp


def written(repo: Path, conn: sqlite3.Connection, inp: AreaInput, *answers: dict[str, object]) -> Written:
    """What the page keeps once the model has given `answers`, in order, and no more."""
    asker = ScriptedAsker({"map_area": [json.dumps(a) for a in answers]})
    result = write_area(Caller(asker, store_path(repo), PipelineConfig()), conn, inp)
    assert asker.count("map_area") == len(answers)
    return result


def test_sentences_and_edit_points_carry_the_file_and_line_of_what_they_quote(tmp_path: Path) -> None:
    repo, conn, inp = checkout(tmp_path)
    area = written(repo, conn, inp, checkout_area(conn))
    assert area.what == [
        Sentence(
            text="Checkout reads a coupon code from `SHOP_COUPON` and passes it to `apply_discount`.",
            places=[Place(path="shop/checkout.py", line=7)],
        ),
        Sentence(
            text="A code that is not in the table raises an error instead of being ignored.",
            places=[Place(path="shop/coupons.py", line=14)],
        ),
    ]
    assert [s.places for s in area.after] == [[Place(path="shop/coupons.py", line=15)]]
    assert area.edit == [
        EditPoint(label="Largest percent a coupon may take", place=Place(path="shop/coupons.py", line=6)),
        EditPoint(label="The table of codes", place=Place(path="shop/coupons.py", line=3)),
    ]


def test_a_reason_from_the_commit_message_names_the_commit(tmp_path: Path) -> None:
    """The model quotes part of the message's body; the page shows the sentence it sits in."""
    repo, conn, inp = checkout(tmp_path)
    sha = commit_id(conn).removeprefix("commit:")
    assert written(repo, conn, inp, checkout_area(conn, "commit")).why == Why(
        text="Marketing hands out codes at events and wants them to work the same day.",
        source=Source(
            kind="commit",
            label=f"commit {sha}: Add coupon codes to checkout",
            quote="Marketing hands out codes at events and wants them to work the same day.",
        ),
    )


def test_a_reason_from_a_code_comment_names_the_comments_line(tmp_path: Path) -> None:
    repo, conn, inp = checkout(tmp_path)
    assert written(repo, conn, inp, checkout_area(conn, "comment")).why == Why(
        text="The cap is there so a typo in the table cannot give the shop away.",
        source=Source(
            kind="comment",
            label="comment at shop/coupons.py:5",
            quote="A typo in the table must not give the shop away",
            place=Place(path="shop/coupons.py", line=5),
        ),
    )


def test_a_reason_from_a_plan_in_the_repo_names_the_plans_line(tmp_path: Path) -> None:
    """The plan was written before this change and is not part of it."""
    repo, conn, inp = checkout(tmp_path)
    assert written(repo, conn, inp, checkout_area(conn, "document")).why == Why(
        text="The plan keeps every code in one table so adding one is easy to review.",
        source=Source(
            kind="document",
            label="plan at docs/plans/coupons.md:7",
            quote=(
                "Keep every code in shop/coupons.py as a plain table, so adding one is a one-line change a "
                "reviewer can read."
            ),
            place=Place(path="docs/plans/coupons.md", line=7),
        ),
    )


def test_a_reason_the_session_passed_in_is_shown_as_the_sessions_own_words(tmp_path: Path) -> None:
    repo, conn, inp = checkout(tmp_path, SESSION_WORDS)
    assert written(repo, conn, inp, checkout_area(conn, "session")).why == Why(
        text="Marketing asked for codes it can hand out at events.",
        source=Source(kind="session", label=IN_SESSION, quote=SESSION_WORDS),
    )


def test_words_quoted_from_one_line_of_a_wrapped_sentence_are_shown_with_all_of_it(tmp_path: Path) -> None:
    """The first live map showed "Every answer is cached, so a rerun" and stopped there. The quoted words
    fill one line of the message's third sentence, which starts and ends on that line's neighbors."""
    repo, conn, inp = checkout(tmp_path)
    quoted = {
        "text": "A mistyped code should not pass unnoticed.",
        "source": "commit",
        "citation": {"unit_id": commit_id(conn), "quote": "is refused instead of ignored, so a customer"},
    }
    why = written(repo, conn, inp, {**checkout_area(conn), "why": quoted}).why
    assert why.source is not None and why.source.quote == (
        "A code the table does not know is refused instead of ignored, so a customer never thinks a "
        "mistyped code was applied."
    )


def test_a_reason_that_starts_with_probably_is_a_guess_whatever_it_cites(tmp_path: Path) -> None:
    """In the first live map one area's reason began "Probably" and cited a document that only names the
    file, so a guess was shown with a source."""
    repo, conn, inp = checkout(tmp_path)
    cited = {**map_fakes.why_from(conn, "commit"), "text": "Probably so the shop can run promotions."}
    why = written(repo, conn, inp, {**checkout_area(conn), "why": cited}).why
    assert why == Why(text="Probably so the shop can run promotions.", source=None)


def test_a_reason_nobody_wrote_down_is_a_guess(tmp_path: Path) -> None:
    repo, conn, inp = checkout(tmp_path)
    why = written(repo, conn, inp, checkout_area(conn, "guess")).why
    assert why == Why(text="Probably so the shop can run promotions.", source=None)


def test_a_reason_whose_quote_is_not_in_its_source_is_asked_for_again_then_shown_as_a_guess(
    tmp_path: Path,
) -> None:
    repo, conn, inp = checkout(tmp_path)
    invented = {
        **checkout_area(conn),
        "why": {
            "text": "Finance wanted discounts in before the quarter closed.",
            "source": "commit",
            "citation": {"unit_id": commit_id(conn), "quote": "before the quarter closes"},
        },
    }
    asker = ScriptedAsker({"map_area": [json.dumps(invented), json.dumps(invented)]})
    area = write_area(Caller(asker, store_path(repo), PipelineConfig()), conn, inp)
    assert f"- why: quote not found verbatim in {commit_id(conn)}: 'before the quarter closes'" in (
        asker.asks[1].user
    )
    assert area.why == Why(text="Finance wanted discounts in before the quarter closed.", source=None)
    assert len(area.what) == 2  # the sentences whose quotes hold are kept


def test_a_sentence_whose_quote_is_not_in_the_code_is_asked_for_again_then_dropped(tmp_path: Path) -> None:
    repo, conn, inp = checkout(tmp_path)
    answer = checkout_area(conn)
    made_up = {
        "text": "Every coupon is logged for the finance team.",
        "citations": [{"unit_id": key(conn, CHECKOUT), "quote": "log.info(coupon)"}],
    }
    wrong = {**answer, "what": [*answer["what"], made_up]}
    asker = ScriptedAsker({"map_area": [json.dumps(wrong), json.dumps(wrong)]})
    area = write_area(Caller(asker, store_path(repo), PipelineConfig()), conn, inp)
    assert (
        "- what sentence 3: quote not found verbatim in shop/checkout.py::checkout@L6" in asker.asks[1].user
    )
    assert [s.text for s in area.what] == [
        "Checkout reads a coupon code from `SHOP_COUPON` and passes it to `apply_discount`.",
        "A code that is not in the table raises an error instead of being ignored.",
    ]


def test_a_sentence_may_only_quote_what_its_own_area_was_shown(tmp_path: Path) -> None:
    """The settings file belongs to the other area, so the checkout area's call never saw it."""
    repo, conn, inp = checkout(tmp_path)
    answer = checkout_area(conn)
    elsewhere = {
        "text": "The settings file turns coupons on.",
        "citations": [{"unit_id": key(conn, SETTINGS), "quote": "coupons = true"}],
    }
    wrong = {**answer, "after": [elsewhere]}
    area = written(repo, conn, inp, wrong, wrong)
    assert area.after == []


def test_an_answer_with_no_sentence_that_checks_out_leaves_the_area_unwritten(tmp_path: Path) -> None:
    repo, conn, inp = checkout(tmp_path)
    made_up = {
        "text": "Every coupon is logged for the finance team.",
        "citations": [{"unit_id": key(conn, CHECKOUT), "quote": "log.info(coupon)"}],
    }
    nothing = {**checkout_area(conn), "what": [made_up]}
    with pytest.raises(UnwrittenError, match="no sentence about what it does passed the citation check"):
        written(repo, conn, inp, nothing, nothing)
