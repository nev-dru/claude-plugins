import argparse
import json
import os

from shop import pricing
from shop.checkout import checkout


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="shop")
    parser.add_argument("cart", help="path to a cart JSON file")
    parser.add_argument("--percent", type=float, default=0.0)
    parser.add_argument("--currency", default=os.environ.get("SHOP_CURRENCY", "USD"))
    parser.add_argument("--discount", default=None, help="name of an extra discount, such as bulk")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    with open(args.cart) as handle:
        cart = json.load(handle)
    amount = checkout(cart, args.percent)
    if args.discount:
        amount = getattr(pricing, f"{args.discount}_discount")(cart, amount)
    print(f"{amount:.2f} {args.currency}")
    return 0
