from shop.models import Cart


def checkout(cart: Cart) -> int:
    if not cart.items:
        raise ValueError("empty cart")
    return cart.subtotal()
