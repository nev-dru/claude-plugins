"""Prices, discounts and tax for a cart."""

TAX_RATE = 0.08


def total(items: list[dict]) -> float:
    return sum(item["price"] * item["qty"] for item in items)


def apply_discount(amount: float, percent: float) -> float:
    return round(amount * (1 - percent / 100), 2)


def with_tax(amount: float) -> float:
    return round(amount * (1 + TAX_RATE), 2)
