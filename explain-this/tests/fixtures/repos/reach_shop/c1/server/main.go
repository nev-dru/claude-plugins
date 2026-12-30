package main

import (
	"fmt"

	"example.com/shop/pricing"
)

func main() {
	fmt.Println(pricing.Total([]float64{2.5, 4}, []int{2, 1}))
}
