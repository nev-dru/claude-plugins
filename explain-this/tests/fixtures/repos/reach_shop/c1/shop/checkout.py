from shop.pricing import apply_discount, total, with_tax


def checkout(cart: list[dict], percent: float) -> float:
    return with_tax(apply_discount(total(cart), percent))
