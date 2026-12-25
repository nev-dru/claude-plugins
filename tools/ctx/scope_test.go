package main

import (
	"strings"
	"testing"
)

func ids(cards []Card) string {
	var out []string
	for _, c := range cards {
		out = append(out, c.ID[len(c.ID)-1:])
	}
	return strings.Join(out, "")
}

func TestSearchScopedToRepoIncludesPathScopedEntries(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	// "retries" matches A (path:rumbaw//src/pay/**), C (repo:rumbaw, disputed) and B (deprecated)
	cards, err := search(db, searchOpts{Query: "retries retry", Limit: 10, Scope: scope{Repo: "rumbaw"}})
	if err != nil {
		t.Fatal(err)
	}
	if got := ids(cards); !strings.Contains(got, "A") || !strings.Contains(got, "C") || strings.Contains(got, "B") {
		t.Fatalf("repo scope wants A and C, not deprecated B: %q", got)
	}
	cards, _ = search(db, searchOpts{Query: "retries retry", Limit: 10, Scope: scope{Repo: "other"}})
	if len(cards) != 0 {
		t.Fatalf("another repo sees nothing: %q", ids(cards))
	}
	cards, _ = search(db, searchOpts{Query: "retries", Limit: 10, Scope: scope{Repo: "rumba"}})
	if len(cards) != 0 {
		t.Fatalf("a repo name is not a prefix match (rumba vs rumbaw): %q", ids(cards))
	}
}

func TestSearchScopedToLabelsAndKind(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	cards, _ := search(db, searchOpts{Query: "retries retry", Limit: 10, Scope: scope{Labels: []labelKV{{"domain", "payments"}}}})
	if ids(cards) != "A" {
		t.Fatalf("domain=payments wants only A: %q", ids(cards))
	}
	cards, _ = search(db, searchOpts{Query: "retries retry", Limit: 10, Scope: scope{Labels: []labelKV{{"domain", "payments"}, {"initiative", "x"}}}})
	if len(cards) != 0 {
		t.Fatalf("labels AND together: %q", ids(cards))
	}
	cards, _ = search(db, searchOpts{Query: "retries retry", Limit: 10, Kind: "convention", Scope: scope{Repo: "rumbaw"}})
	if ids(cards) != "C" {
		t.Fatalf("kind narrows a repo scope: %q", ids(cards))
	}
}

func TestListScopedToRepo(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	text, err := list(db, false, scope{Repo: "rumbaw"})
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{"Billing retries", "Retries use exponential backoff", "Logs are JSON lines"} {
		if !strings.Contains(text, want) {
			t.Fatalf("list --repo rumbaw misses %q:\n%s", want, text)
		}
	}
	if strings.Contains(text, "Old retry rule") {
		t.Fatalf("deprecated entries need --all:\n%s", text)
	}
	text, _ = list(db, true, scope{Repo: "rumbaw"})
	if !strings.Contains(text, "Old retry rule · decision (deprecated)") {
		t.Fatalf("--all includes deprecated:\n%s", text)
	}
	text, _ = list(db, false, scope{Labels: []labelKV{{"initiative", "nothing"}}})
	if text != "no entries for initiative=nothing\n" {
		t.Fatalf("empty scope says so: %q", text)
	}
}

func TestLabelFlagParsing(t *testing.T) {
	var l labelFlags
	if err := l.Set("domain=payments"); err != nil || l[0] != (labelKV{"domain", "payments"}) {
		t.Fatalf("parse: %v %+v", err, l)
	}
	for _, bad := range []string{"domain", "=x", "domain="} {
		if err := l.Set(bad); err == nil {
			t.Fatalf("%q should be rejected", bad)
		}
	}
}
