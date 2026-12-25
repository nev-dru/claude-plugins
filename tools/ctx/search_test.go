package main

import (
	"strings"
	"testing"
)

func TestFtsQueryQuotesAndOrs(t *testing.T) {
	got := ftsQuery(`docs/ci.md foo"bar -x OR`)
	want := `"docs/ci.md" OR "foo""bar" OR "-x" OR "OR"`
	if got != want {
		t.Fatalf("got %s want %s", got, want)
	}
}

func TestSearchQuerySanitizing(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	for _, q := range []string{`docs/ci.md`, `foo"bar`, `-x`, `OR`, `(`, `"`, ``} {
		if _, err := search(db, searchOpts{Query: q, Limit: 10}); err != nil {
			t.Fatalf("query %q errored: %v", q, err)
		}
	}
}

func TestSearchFindsIdentifierAndParaphraseWords(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	cards, err := search(db, searchOpts{Query: "RUMBA_REPORT_MARKDOWN", Limit: 10})
	if err != nil || len(cards) != 1 || cards[0].ID != "01J9ZK3Q7R8M2V5X1B4N6D8F0A" {
		t.Fatalf("identifier search: %v %+v", err, cards)
	}
	cards, _ = search(db, searchOpts{Query: "which header stops double charges on retry", Limit: 10})
	if len(cards) == 0 || cards[0].ID != "01J9ZK3Q7R8M2V5X1B4N6D8F0A" {
		t.Fatalf("OR semantics should still find the entry: %+v", cards)
	}
}

func TestSearchExcludesDeprecatedUnlessHistory(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	cards, _ := search(db, searchOpts{Query: "retries", Limit: 10})
	for _, c := range cards {
		if c.Status == "deprecated" {
			t.Fatalf("deprecated entry returned: %+v", c)
		}
	}
	disputed := false
	for _, c := range cards {
		disputed = disputed || c.Status == "disputed"
	}
	if !disputed {
		t.Fatalf("disputed entries must stay visible by default (flagged), got %+v", cards)
	}
	cards, _ = search(db, searchOpts{Query: "retries", Limit: 10, History: true})
	if len(cards) != 3 {
		t.Fatalf("history should return all three, got %d", len(cards))
	}
}

func TestSearchDedupesToOneCardPerEntry(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	cards, _ := search(db, searchOpts{Query: "retry key", Limit: 10})
	seen := map[string]bool{}
	for _, c := range cards {
		if seen[c.ID] {
			t.Fatalf("duplicate card %s", c.ID)
		}
		seen[c.ID] = true
	}
}

func TestGetDefaultIsCardSummaryTOC(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	s, err := get(db, "01J9ZK3Q7R8M2V5X1B4N6D8F0A", "", false, 1500, false)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(s, "Contents: Why, Do") || strings.Contains(s, "Pass the key.") {
		t.Fatalf("default get should show TOC not body:\n%s", s)
	}
	s, _ = get(db, "01J9ZK3Q7R8M2V5X1B4N6D8F0A", "Do", false, 1500, false)
	if !strings.Contains(s, "Pass the key.") {
		t.Fatalf("section get:\n%s", s)
	}
	s, _ = get(db, "01J9ZK3Q7R8M2V5X1B4N6D8F0A", "", true, 5, false)
	if !strings.Contains(s, "[truncated") {
		t.Fatalf("max-tokens truncation marker missing:\n%s", s)
	}
}

func TestGetSupersededRedirects(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	s, _ := get(db, "01J9ZK3Q7R8M2V5X1B4N6D8F0B", "", false, 1500, false)
	if !strings.Contains(s, "superseded by team/01J9ZK3Q7R8M2V5X1B4N6D8F0A") {
		t.Fatalf("redirect missing:\n%s", s)
	}
}

func TestRelatedListsLinksBothWays(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	lines, _ := related(db, "01J9ZK3Q7R8M2V5X1B4N6D8F0B", false)
	if len(lines) != 1 || !strings.Contains(lines[0], "superseded_by") {
		t.Fatalf("related: %v", lines)
	}
}
