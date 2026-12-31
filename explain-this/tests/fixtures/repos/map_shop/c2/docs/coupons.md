# Coupons

A coupon is a code a customer gives at checkout to pay less.

## How a code is applied

Checkout reads the code from `SHOP_COUPON` and adds its percent to any other discount.
The percent is looked up in the table in `shop/coupons.py`.
Codes are matched without regard to case, and spaces around them are ignored.

## Adding a code

Add one line to the table: the code in capitals, then the percent it takes off.
Keep the percent at or under the cap, or the cap will apply instead.
Ask whoever runs the promotion for the end date and put it in the pull request.

## The cap

No code takes more than 30 percent off, whatever the table says.
Raise the cap only with the shop owner's agreement.

## When a code is wrong

A code that is not in the table stops the checkout with an error.
The customer sees the error and can type the code again.
