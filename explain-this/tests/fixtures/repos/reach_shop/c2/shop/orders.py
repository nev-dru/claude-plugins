class Order:
    def __init__(self, cart: list[dict]) -> None:
        self.cart = cart
        self.refunded = False

    def refund(self) -> float:
        self.refunded = True
        paid = sum(item["price"] * item["qty"] for item in self.cart)
        return round(paid * 0.95, 2)
