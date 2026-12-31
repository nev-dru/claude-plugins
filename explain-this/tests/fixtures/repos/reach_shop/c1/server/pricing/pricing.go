package pricing

// Total adds up price times quantity for every line.
func Total(prices []float64, qty []int) float64 {
	sum := 0.0
	for i, price := range prices {
		sum += price * float64(qty[i])
	}
	return sum
}
