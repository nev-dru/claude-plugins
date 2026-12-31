"""What a change reaches outside itself, worked out from the index.

Intent: "unchanged code that calls, imports or inherits changed symbols; changed
signatures and whether each caller was updated; changed dependencies, settings, environment variables,
migrations and command flags; and changed code no test reaches", "Show certain and possible apart, and say
what cannot be seen (dynamic calls, other repositories). Add a command that prints the result as text and
JSON."

Fixture: `reach_shop`, a small shop with Python, TypeScript, JavaScript and Go parts whose second commit adds
coupons."""

import json
from pathlib import Path

import pytest

from explain_this.adapters.code import CodeAdapter
from explain_this.adapters.git import resolve_changes
from explain_this.blast import BlastRadius, analyze
from explain_this.cli import main
from explain_this.store.db import open_store
from tests.repo_builder import build_repo


def radius_of(repo: Path, store: Path, rev_range: str | None = None) -> BlastRadius:
    conn = open_store(store)
    report = CodeAdapter(repo, rev_range).load(str(repo), conn)
    return analyze(conn, resolve_changes(repo, rev_range), report.skipped)


@pytest.fixture(scope="module")
def shop(tmp_path_factory: pytest.TempPathFactory) -> BlastRadius:
    """The coupon change: `apply_discount` gains a parameter, `PriceRule.applies`, `Order.refund`, the tax
    rate, the TypeScript `cartTotal` and Go's `Total` change, `bulk_discount`, `COUPONS` and `__all__` are
    new, and `legacy_total` goes."""
    tmp = tmp_path_factory.mktemp("reach")
    return radius_of(build_repo("reach_shop", tmp), tmp / "store.db")


def test_changed_definitions(shop: BlastRadius) -> None:
    """The diff also covers `with_tax`, which only moved down the file: its text is the same on both
    sides, so it is not changed. A class is "changed inside" when only its methods are."""
    assert [(r.symbol.path, r.symbol.name, r.change) for r in shop.changed] == [
        ("server/pricing/pricing.go", "Total", "changed"),
        ("shop/checkout.py", "checkout", "changed"),
        ("shop/cli.py", "build_parser", "changed"),
        ("shop/cli.py", "main", "changed"),
        ("shop/orders.py", "Order", "changed inside"),
        ("shop/orders.py", "Order.refund", "changed"),
        ("shop/pricing.py", "TAX_RATE", "changed"),
        ("shop/pricing.py", "COUPONS", "added"),
        ("shop/pricing.py", "PriceRule", "changed inside"),
        ("shop/pricing.py", "PriceRule.applies", "changed"),
        ("shop/pricing.py", "apply_discount", "changed"),
        ("shop/pricing.py", "bulk_discount", "added"),
        ("shop/pricing.py", "__all__", "added"),
        ("web/src/cart.ts", "cartTotal", "changed"),
    ]


def test_unchanged_files_with_certain_uses(shop: BlastRadius) -> None:
    """Each of these files imports what it uses, in Python, TypeScript and Go."""
    assert [f.path for f in shop.outside_certain.product] == [
        "server/main.go",
        "shop/invoice.py",
        "shop/rules.py",
        "web/src/checkout.ts",
    ]
    assert [f.path for f in shop.outside_certain.tests] == [
        "server/pricing/pricing_test.go",
        "tests/test_orders.py",
        "tests/test_pricing.py",
    ]


def test_a_file_is_listed_for_importing_inheriting_and_calling(shop: BlastRadius) -> None:
    """`shop/rules.py` imports `PriceRule`, builds `MemberRule` on it and calls `super().applies`."""
    rules = next(f for f in shop.outside_certain.product if f.path == "shop/rules.py")
    assert [(u.edge, u.target.name, u.lines) for u in rules.uses] == [
        ("imports", "PriceRule", [1]),
        ("inherits", "PriceRule", [4]),
        ("calls", "PriceRule.applies", [8]),
    ]


def test_name_only_uses_are_listed_apart_as_possible(shop: BlastRadius) -> None:
    """`order.refund()` in `shop/report.py` and `tests/helpers.py`: nothing gives the type of `order`."""
    assert [f.path for f in shop.outside_possible.product] == ["shop/report.py"]
    assert [f.path for f in shop.outside_possible.tests] == ["tests/helpers.py"]


def test_changed_signature_says_which_callers_were_updated(shop: BlastRadius) -> None:
    """`shop/checkout.py` passes the new argument on a changed line; the other two calls are untouched."""
    assert [(s.symbol.name, s.before, s.after) for s in shop.signatures] == [
        (
            "apply_discount",
            "def apply_discount(amount: float, percent: float) -> float",
            "def apply_discount(amount: float, percent: float, coupon: str | None = None) -> float",
        )
    ]
    assert [(c.path, c.symbol, c.state) for c in shop.signatures[0].certain] == [
        ("shop/checkout.py", "checkout", "updated"),
        ("shop/invoice.py", "invoice_total", "not updated"),
        ("tests/test_pricing.py", "test_apply_discount_takes_a_percentage_off", "not updated"),
    ]
    assert shop.signatures[0].possible == []


def test_removed_definition_whose_name_is_still_used(shop: BlastRadius) -> None:
    """`shop/report.py` still calls `pricing.legacy_total`."""
    assert [(r.path, r.name, r.still_named) for r in shop.removed] == [
        ("shop/pricing.py", "legacy_total", ["shop/report.py:15"])
    ]


def test_changed_dependencies(shop: BlastRadius) -> None:
    assert [(d.file, d.group, d.name, d.change, d.before, d.after) for d in shop.dependencies] == [
        ("pyproject.toml", "project.dependencies", "requests", "changed", ">=2.31", ">=2.32"),
        ("pyproject.toml", "project.dependencies", "stripe", "added", None, ">=9"),
    ]


def test_changed_settings(shop: BlastRadius) -> None:
    """The payment token changes and is reported without either value; `max_tokens` is a size, not a
    credential, and shows its values."""
    assert [(s.file, s.key, s.change, s.before, s.after) for s in shop.settings] == [
        ("pyproject.toml", "project.version", "changed", "0.3.0", "0.4.0"),
        ("settings.toml", "checkout.coupons", "added", None, "true"),
        ("settings.toml", "checkout.max_items", "changed", "50", "100"),
        ("settings.toml", "payments.api_token", "changed", "(hidden)", "(hidden)"),
        ("settings.toml", "search.max_tokens", "changed", "64", "128"),
    ]


def test_changed_environment_variables(shop: BlastRadius) -> None:
    """`SHOP_CURRENCY` is read before and after the change, so only the new variable is listed."""
    assert [(e.name, e.change, e.sites) for e in shop.environment] == [
        ("SHOP_COUPON", "added", ["shop/checkout.py:7"])
    ]


def test_changed_migrations(shop: BlastRadius) -> None:
    assert [(m.path, m.change) for m in shop.migrations] == [("migrations/0002_coupons.sql", "added")]


def test_changed_command_flags(shop: BlastRadius) -> None:
    assert [(f.file, f.kind, f.name, f.change) for f in shop.flags] == [
        ("shop/cli.py", "flag", "--discount", "added")
    ]


def test_changed_code_no_test_reaches(shop: BlastRadius) -> None:
    """Tests call `apply_discount` (which reads `COUPONS`), `MemberRule.applies` (which calls
    `PriceRule.applies`) and Go's `Total`: four reached. `Order.refund` is reached only through the
    name-only call in `tests/helpers.py`. Nothing in the tests leads to the rest. The new `__all__` is not
    asked about: Python reads it and no code names it."""
    assert shop.untested.reached == 4
    assert [r.name for r in shop.untested.possibly_reached] == ["Order.refund"]
    assert [r.name for r in shop.untested.not_reached] == [
        "checkout",
        "build_parser",
        "main",
        "TAX_RATE",
        "bulk_discount",
        "cartTotal",
    ]


def test_says_what_it_cannot_see(shop: BlastRadius) -> None:
    """The changed `main` picks a discount function with `getattr`, a call no link can show."""
    notes = {note.what: note.examples for note in shop.cannot_see}
    assert notes["Names chosen while the program runs"] == ["shop/cli.py:24"]
    assert notes["Other repositories and services"] == []


def test_command_prints_text_with_certain_and_possible_apart(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Runs under the suite's network guard, which fails any test that opens a connection."""
    repo = build_repo("reach_shop", tmp_path)
    assert main(["blast", "--repo", str(repo)]) == 0
    lines = capsys.readouterr().out.split("\n")
    start = lines.index("Unchanged code that uses what changed")
    assert lines[start + 1] == "  Certain: 4 product files, 3 test files"
    assert "  Possible: 1 product file, 1 test file" in lines


def test_command_prints_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = build_repo("reach_shop", tmp_path)
    assert main(["blast", "--repo", str(repo), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [f["path"] for f in data["outside_possible"]["product"]] == ["shop/report.py"]
    assert (data["files_changed"], len(data["outside_certain"]["product"])) == (9, 4)
