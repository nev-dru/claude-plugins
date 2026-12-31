package shop

type Item struct {
	SKU        string
	PriceCents int
	Qty        int
}

type Cart struct {
	Items []Item
}

func (c *Cart) Subtotal() int {
	total := 0
	for _, it := range c.Items {
		total += lineTotal(it)
	}
	return total
}

func lineTotal(it Item) int {
	return it.PriceCents * it.Qty
}
