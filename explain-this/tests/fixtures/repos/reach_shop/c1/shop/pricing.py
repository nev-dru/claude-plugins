"""Prices, discounts and tax for a cart."""

TAX_RATE = 0.08


class PriceRule:
    """A rule that says whether an item can be sold."""

    def applies(self, item: dict) -> bool:
        return item["price"] > 0


def total(items: list[dict]) -> float:
    return sum(item["price"] * item["qty"] for item in items)


def apply_discount(amount: float, percent: float) -> float:
    return round(amount * (1 - percent / 100), 2)


def with_tax(amount: float) -> float:
    return round(amount * (1 + TAX_RATE), 2)


def legacy_total(items: list[dict]) -> float:
    return sum(item["price"] for item in items)
