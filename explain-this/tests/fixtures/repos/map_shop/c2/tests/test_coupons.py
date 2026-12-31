import pytest

from shop.coupons import coupon_percent
from shop.pricing import apply_discount


def test_a_known_code_takes_its_percent_off():
    assert apply_discount(200.0, 0, "spring10") == 180.0


def test_no_code_takes_more_than_the_cap():
    assert coupon_percent("TEAM40") == 30.0


def test_an_unknown_code_is_refused():
    with pytest.raises(ValueError):
        coupon_percent("FREE100")
