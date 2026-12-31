"""Prices, discounts and tax for a cart."""

TAX_RATE = 0.09

COUPONS = {"WELCOME5": 5.0, "SPRING10": 10.0}


class PriceRule:
    """A rule that says whether an item can be sold."""

    def applies(self, item: dict) -> bool:
        return item["price"] > 0 and item["qty"] > 0


def total(items: list[dict]) -> float:
    return sum(item["price"] * item["qty"] for item in items)


def apply_discount(amount: float, percent: float, coupon: str | None = None) -> float:
    if coupon is not None:
        percent += COUPONS.get(coupon.upper(), 0.0)
    return round(amount * (1 - percent / 100), 2)


def bulk_discount(items: list[dict], amount: float) -> float:
    units = sum(item["qty"] for item in items)
    return round(amount * 0.9, 2) if units >= 10 else amount


def with_tax(amount: float) -> float:
    return round(amount * (1 + TAX_RATE), 2)


__all__ = ["PriceRule", "apply_discount", "bulk_discount", "total", "with_tax"]
