from shop.models import Cart, Item


def test_subtotal() -> None:
    cart = Cart()
    cart.add(Item("a", 250, 2))
    assert cart.subtotal() == 500
