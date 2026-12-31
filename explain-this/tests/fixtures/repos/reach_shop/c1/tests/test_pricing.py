from shop.pricing import apply_discount, total
from shop.rules import MemberRule


def test_apply_discount_takes_a_percentage_off():
    assert apply_discount(200.0, 10) == 180.0


def test_total_multiplies_price_by_quantity():
    assert total([{"price": 2.5, "qty": 2}, {"price": 4.0, "qty": 1}]) == 9.0


def test_member_rule_needs_a_member():
    assert MemberRule().applies({"price": 3.0, "qty": 1, "member": True})
