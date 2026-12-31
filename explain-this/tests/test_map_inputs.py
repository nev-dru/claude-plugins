"""What one area's call is shown. Intent: "Keep cost down … documents and
lock files, so summarize those instead of sending them whole", and a reason may come from a "code comment",
so the comment has to reach the model with the line it sits on."""

from dataclasses import replace
from pathlib import Path

from explain_this.changemap.inputs import area_input
from explain_this.changemap.prepare import AreaJob
from tests import map_fakes
from tests.map_fakes import CHECKOUT_AREA, CHECKOUT_FILES, map_shop, prepared


def jobs(tmp_path: Path) -> tuple[AreaJob, AreaJob]:
    repo, conn = map_shop(tmp_path)
    return map_fakes.jobs(prepared(repo, conn))


def sent(job: AreaJob) -> dict[str, str]:
    return {row.path: row.sent for row in job.rows}


def test_a_long_changed_document_is_sent_as_headings_with_the_line_under_each(tmp_path: Path) -> None:
    _, rest = jobs(tmp_path)
    assert rest.inp is not None
    request = rest.inp.request
    assert "[outline: 10 of 25 lines; the number before each line is not part of it]" in request
    assert "   11  ## Adding a code\n   13  Add one line to the table: the code in capitals" in request
    assert "Codes are matched without regard to case" not in request  # line 8, deeper in a section
    assert sent(rest)["docs/coupons.md"] == "outline"


def test_a_short_changed_passage_of_a_document_is_sent_whole(tmp_path: Path) -> None:
    """Five added lines cost less whole than an outline would save."""
    _, rest = jobs(tmp_path)
    assert rest.inp is not None
    assert "A code that is not in the table stops the checkout with an error.\n\n\n###" in rest.inp.request
    assert sent(rest)["README.md"] == "full"


def test_lock_files_and_test_data_are_named_with_their_size_and_never_sent(tmp_path: Path) -> None:
    checkout, rest = jobs(tmp_path)
    assert checkout.inp is not None and rest.inp is not None
    assert "- uv.lock (config, changed, +2 -2), not shown: a lock file" in rest.inp.request
    assert "8.3.4" not in rest.inp.request  # the lock file's new pytest version
    data = "- tests/fixtures/carts/big.json (test data, added, +5 -0), not shown: test data, named only"
    assert data in checkout.inp.request
    assert "desk lamp" not in checkout.inp.request  # a row of the cart
    assert sent(rest)["uv.lock"] == "summary"
    assert sent(checkout)["tests/fixtures/carts/big.json"] == "summary"


def test_a_comment_above_a_changed_definition_reaches_the_model_with_its_line(tmp_path: Path) -> None:
    """The index shows a changed definition without the comment above it, where the reason is written."""
    checkout, _ = jobs(tmp_path)
    assert checkout.inp is not None
    comment = "    5  # A typo in the table must not give the shop away, so no code takes more than this."
    assert comment in checkout.inp.request
    assert "[the changed lines outside any definition; the number before each line is not part of it]" in (
        checkout.inp.request
    )


def test_an_area_over_its_budget_keeps_the_first_lines_of_each_definition(tmp_path: Path) -> None:
    """Under a budget smaller than the area's code, the definitions that ship are cut to their first
    lines before any is dropped, the tests go first, and the file list says each is shown in part."""
    repo, conn = map_shop(tmp_path)
    p = prepared(repo, conn)
    rows = [row for row in p.changed.rows if row.path in CHECKOUT_FILES]
    tight = area_input(replace(p.material, budget=450), CHECKOUT_AREA, rows, [])
    request = tight.request
    assert "[first 1 of 7 lines; the number before each line is not part of it]" in request
    assert "    9  def coupon_percent(code: str | None) -> float:" in request
    assert "raise ValueError" not in request  # line 14 of that definition
    assert "Not shown, for size: shop/pricing.py::apply_discount@L12, tests/test_coupons.py@" in request
    assert "- shop/coupons.py (code, added, +15 -0), shown in part" in request
    assert "shop/pricing.py::apply_discount@L12" not in tight.units  # what is not shown cannot be cited
