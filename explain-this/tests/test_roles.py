import pytest

from explain_this.adapters.roles import file_role, files_by_role


@pytest.mark.parametrize(
    ("path", "role"),
    [
        ("explain_this/llm.py", "code"),
        ("tests/test_llm.py", "test"),
        ("player/tests/events.test.cjs", "test"),
        ("pkg/discount_test.go", "test"),
        ("tests/recorded/py_shop/review-1.json", "test data"),
        ("tests/fixtures/repos/py_shop/c2/shop/pricing.py", "test data"),
        ("tests/expected.txt", "test data"),
        ("README.md", "docs"),
        ("docs/plans/specs/a.md", "docs"),
        ("pyproject.toml", "config"),
        ("Makefile", "config"),
        # From here on: "some files get the wrong kind, such as specs/openapi.yaml" (a reported flaw).
        ("specs/openapi.yaml", "config"),
        ("specs/openapi.json", "config"),
        ("api/openapi.spec.yaml", "config"),
        ("spec/models/cart_spec.rb", "test"),
        ("specs/cart.ts", "test"),
        ("spec/support/users.json", "test data"),
        ("spec/cassettes/stripe.yml", "test data"),
        ("tests/compose.yaml", "test data"),
        ("samples/checkout/app.py", "code"),
        ("samples/checkout/pyproject.toml", "config"),
        ("samples/checkout/orders.json", "test data"),
        ("conftest.py", "test"),
        ("shop/conftest.py", "test"),
        ("INSTALL.MD", "docs"),
        ("setup.CFG", "config"),
        ("tests/TOTALS.SQL", "test"),
    ],
)
def test_file_role(path: str, role: str) -> None:
    assert file_role(path) == role


def test_many_files_in_one_place_are_counted() -> None:
    recorded = [f"tests/recorded/py_shop/r{i}.json" for i in range(16)]
    assert files_by_role(["tests/record.py", *recorded]) == (
        "- test: tests/record.py\n- test data: 16 files in tests/recorded/py_shop/"
    )
