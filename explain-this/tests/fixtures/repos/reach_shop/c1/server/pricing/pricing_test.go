package pricing

import "testing"

func TestTotal(t *testing.T) {
	if got := Total([]float64{2.5, 4}, []int{2, 1}); got != 9 {
		t.Fatalf("Total = %v, want 9", got)
	}
}
