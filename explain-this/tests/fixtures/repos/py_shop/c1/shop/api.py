from shop.checkout import checkout
from shop.models import Cart


def handle_checkout(cart: Cart) -> dict[str, int]:
    return {"total": checkout(cart)}
