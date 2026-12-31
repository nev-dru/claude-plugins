from shop.pricing import apply_discount, total


def invoice_lines(cart: list[dict], percent: float) -> list[str]:
    amount = apply_discount(total(cart), percent)
    return [f"{item['name']} x{item['qty']}" for item in cart] + [f"Total {amount:.2f}"]
