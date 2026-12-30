import subprocess

from shop import pricing


def rows(orders) -> list[dict]:
    return list({"cart": order.cart, "refunded": order.refunded} for order in orders)


def refund_all(orders) -> float:
    return sum(order.refund() for order in orders)


def legacy_rows(orders) -> list[float]:
    return [pricing.legacy_total(order.cart) for order in orders]


def export(path: str) -> None:
    subprocess.run(["gzip", "--keep", path], check=True)
