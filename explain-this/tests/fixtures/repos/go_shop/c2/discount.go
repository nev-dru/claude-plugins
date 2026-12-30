package shop

import "errors"

const MaxDiscountPercent = 50

func ApplyDiscount(totalCents, percent int) (int, error) {
	if percent < 0 || percent > MaxDiscountPercent {
		return 0, errors.New("discount out of range")
	}
	return totalCents - totalCents*percent/100, nil
}
