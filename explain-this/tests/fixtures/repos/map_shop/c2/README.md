# Shop

A small shop: carts, prices and checkout.

## Checkout

`checkout(cart, percent)` returns what the customer pays, tax included.

## Coupons

Set `SHOP_COUPON` to a code from `shop/coupons.py` and checkout takes its percent off as well.
A code that is not in the table stops the checkout with an error.

## Tests

Run `pytest` from the repository root.
