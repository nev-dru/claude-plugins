from shop.models import Cart

MAX_DISCOUNT_PERCENT = 50


def apply_discount(total_cents: int, percent: int) -> int:
    if percent < 0 or percent > MAX_DISCOUNT_PERCENT:
        raise ValueError("discount out of range")
    return total_cents - (total_cents * percent) // 100


def discounted_total(cart: Cart, percent: int) -> int:
    return apply_discount(cart.subtotal(), percent)
