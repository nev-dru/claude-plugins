from dataclasses import dataclass


@dataclass
class Item:
    sku: str
    price_cents: int
    qty: int = 1


class Cart:
    def __init__(self) -> None:
        self.items: list[Item] = []

    def add(self, item: Item) -> None:
        self.items.append(item)

    def subtotal(self) -> int:
        return sum(line_total(i) for i in self.items)


def line_total(item: Item) -> int:
    return item.price_cents * item.qty
