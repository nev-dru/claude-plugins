"""Prices, discounts and tax for a cart."""

from shop.coupons import coupon_percent

TAX_RATE = 0.08


def total(items: list[dict]) -> float:
    return sum(item["price"] * item["qty"] for item in items)


def apply_discount(amount: float, percent: float, coupon: str | None = None) -> float:
    percent += coupon_percent(coupon)
    return round(amount * (1 - percent / 100), 2)


def with_tax(amount: float) -> float:
    return round(amount * (1 + TAX_RATE), 2)
