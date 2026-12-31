import argparse
import json
import os

from shop.checkout import checkout


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="shop")
    parser.add_argument("cart", help="path to a cart JSON file")
    parser.add_argument("--percent", type=float, default=0.0)
    parser.add_argument("--currency", default=os.environ.get("SHOP_CURRENCY", "USD"))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    with open(args.cart) as handle:
        cart = json.load(handle)
    print(f"{checkout(cart, args.percent):.2f} {args.currency}")
    return 0
