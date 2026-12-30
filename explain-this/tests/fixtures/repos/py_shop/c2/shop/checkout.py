from shop.models import Cart
from shop.pricing import discounted_total


def checkout(cart: Cart, discount_percent: int = 0) -> int:
    if not cart.items:
        raise ValueError("empty cart")
    return discounted_total(cart, discount_percent)
