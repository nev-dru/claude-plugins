package shop

import "errors"

func Checkout(c *Cart, discountPercent int) (int, error) {
	if len(c.Items) == 0 {
		return 0, errors.New("empty cart")
	}
	return ApplyDiscount(c.Subtotal(), discountPercent)
}
