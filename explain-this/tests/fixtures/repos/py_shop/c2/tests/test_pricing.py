import pytest

from shop.pricing import apply_discount


def test_apply_discount() -> None:
    assert apply_discount(1000, 10) == 900


def test_discount_out_of_range() -> None:
    with pytest.raises(ValueError):
        apply_discount(1000, 60)
