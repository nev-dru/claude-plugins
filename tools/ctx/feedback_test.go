package main

import "testing"

func TestFeedbackRecordValidatesVerdict(t *testing.T) {
	rec, err := feedbackRecord("01J9ZK3Q7R8M2V5X1B4N6D8F0A", "reused", "Idempotency-Key in Edit")
	if err != nil || rec["cmd"] != "feedback" || rec["verdict"] != "reused" || rec["note"] != "Idempotency-Key in Edit" {
		t.Fatalf("record: %v %v", rec, err)
	}
	if _, err := feedbackRecord("source:jira", "stale", ""); err != nil {
		t.Fatalf("source target should be accepted: %v", err)
	}
	if _, err := feedbackRecord("01J9ZK3Q7R8M2V5X1B4N6D8F0A", "useful", ""); err == nil {
		t.Fatal("useful is not a verdict (self-reports are not collected)")
	}
}

// Targets are entry ids or declared sources; a stray flag such as "--section" must never be scored.
func TestFeedbackRejectsNonTargets(t *testing.T) {
	for _, bad := range []string{"--section", "Do", "source:", "01J9ZK3Q7R8M2V5X1B4N6D8F0", "source:Jira Cloud"} {
		if _, err := feedbackRecord(bad, "reused", ""); err == nil {
			t.Errorf("target %q accepted", bad)
		}
	}
	if _, err := feedbackRecord("source:koi-graph", "stale", ""); err != nil {
		t.Fatalf("kebab source refused: %v", err)
	}
}
