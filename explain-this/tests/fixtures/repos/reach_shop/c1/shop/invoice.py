from shop import pricing


def invoice_total(cart: list[dict]) -> float:
    return pricing.with_tax(pricing.apply_discount(pricing.total(cart), 0))
