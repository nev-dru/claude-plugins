"""What code alone says about an area, with no model call. Intent: each area
shows "its blast radius; what will act differently after merging; and where to edit by hand, as file and
line with the tests to run", and "Facts come from code"."""

from pathlib import Path

from explain_this.changemap.group import Grouped
from explain_this.changemap.model import EditPoint, Place, Sentence
from explain_this.changemap.prepare import AreaJob, area_jobs
from tests import map_fakes
from tests.map_fakes import map_shop, prepared

CLI = """import argparse

parser = argparse.ArgumentParser()
sub = parser.add_subparsers()
price = sub.add_parser("price")
price.add_argument("--code")
invoice = sub.add_parser("invoice")
invoice.add_argument("--code")
"""


def jobs(tmp_path: Path) -> tuple[AreaJob, AreaJob]:
    repo, conn = map_shop(tmp_path)
    return map_fakes.jobs(prepared(repo, conn))


def test_the_blast_radius_names_who_uses_the_area_and_what_no_test_reaches(tmp_path: Path) -> None:
    """`shop/invoice.py` and `tests/test_pricing.py` call `apply_discount` and are not in the change;
    nothing tests `checkout`."""
    checkout, rest = jobs(tmp_path)
    assert checkout.facts.blast == [
        Sentence(
            text="1 unchanged file uses what it edits.",
            places=[Place(path="shop/invoice.py", line=1)],
        ),
        Sentence(
            text="1 unchanged test file uses it too.", places=[Place(path="tests/test_pricing.py", line=1)]
        ),
        Sentence(
            text="Changes how `apply_discount` is called.", places=[Place(path="shop/pricing.py", line=12)]
        ),
        Sentence(
            text="2 callers on lines this change left alone: check that each still fits.",
            places=[Place(path="shop/invoice.py", line=5), Place(path="tests/test_pricing.py", line=5)],
        ),
        Sentence(
            text="No test the index can follow reaches `checkout`.",
            places=[Place(path="shop/checkout.py", line=6)],
        ),
    ]
    assert rest.facts.blast == [
        Sentence(text="Nothing outside this area uses what it edits, as far as the index can see.")
    ]


def test_the_blast_radius_names_the_other_areas_of_the_change_that_use_this_one(tmp_path: Path) -> None:
    """With the coupon table in an area of its own, `shop/pricing.py` in the next area imports it."""
    repo, conn = map_shop(tmp_path)
    grouped = Grouped(
        "Add coupon codes to checkout",
        [("The coupon table", ["shop/coupons.py"]), ("Checkout", ["shop/checkout.py", "shop/pricing.py"])],
    )
    table, _ = area_jobs(prepared(repo, conn), grouped)
    assert table.facts.blast[0] == Sentence(text="Inside this change, 1 other area uses it: Checkout.")


def test_what_merging_changes_besides_behaviour_is_read_from_the_change(tmp_path: Path) -> None:
    checkout, rest = jobs(tmp_path)
    assert checkout.facts.surface == [
        Sentence(
            text="Reads 1 environment variable: `SHOP_COUPON`.",
            places=[Place(path="shop/checkout.py", line=7)],
        )
    ]
    assert rest.facts.surface == [
        Sentence(
            text="Adds 1 setting: `checkout.coupons`.",
            places=[Place(path="settings.toml")],
        ),
        Sentence(text="Updates a lock file.", places=[Place(path="uv.lock")]),
    ]


def test_a_flag_that_two_commands_take_is_counted_once(tmp_path: Path) -> None:
    """The first live map said "Adds 26 flags" of 18: `--repo` was counted again for each command."""
    repo, conn = map_shop(tmp_path)
    (repo / "shop" / "cli.py").write_text(CLI)
    [job] = area_jobs(prepared(repo, conn), Grouped("Add a command line", [("Commands", ["shop/cli.py"])]))
    here = [Place(path="shop/cli.py")]
    assert job.facts.surface == [
        Sentence(text="Adds 2 commands: `invoice` and `price`.", places=here),
        Sentence(text="Adds 1 flag: `--code`.", places=here),
    ]


def test_the_tests_to_run_are_the_areas_own_then_the_ones_that_use_its_code(tmp_path: Path) -> None:
    """`tests/test_coupons.py` is part of the change; `tests/test_pricing.py` is not, and calls
    `apply_discount`. The cart in `tests/fixtures/` sits beside tests and is not one."""
    checkout, rest = jobs(tmp_path)
    assert checkout.facts.tests == [Place(path="tests/test_coupons.py"), Place(path="tests/test_pricing.py")]
    assert rest.facts.tests == []


def test_without_a_place_from_the_model_the_edit_points_are_the_definitions_other_files_use(
    tmp_path: Path,
) -> None:
    """`apply_discount` is called from three other files and `coupon_percent` from two; `checkout`, which
    no other file uses, is not offered."""
    checkout, rest = jobs(tmp_path)
    assert checkout.facts.edit == [
        EditPoint(label="`apply_discount` (function)", place=Place(path="shop/pricing.py", line=12)),
        EditPoint(label="`coupon_percent` (function)", place=Place(path="shop/coupons.py", line=9)),
    ]
    assert rest.facts.edit == []
