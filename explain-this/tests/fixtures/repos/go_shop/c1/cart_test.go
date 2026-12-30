package shop

import "testing"

func TestSubtotal(t *testing.T) {
	c := &Cart{Items: []Item{{SKU: "a", PriceCents: 250, Qty: 2}}}
	if c.Subtotal() != 500 {
		t.Fatal("bad subtotal")
	}
}
