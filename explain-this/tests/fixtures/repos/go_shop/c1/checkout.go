package shop

import "errors"

func Checkout(c *Cart) (int, error) {
	if len(c.Items) == 0 {
		return 0, errors.New("empty cart")
	}
	return c.Subtotal(), nil
}
