from shop.pricing import PriceRule


class MemberRule(PriceRule):
    """Only members may buy the item."""

    def applies(self, item: dict) -> bool:
        return item.get("member", False) and super().applies(item)
