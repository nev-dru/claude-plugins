package main

import (
	"strings"
	"testing"
)

func TestRouteMatchesPathGlobs(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	lines, err := route(db, []string{"./src/pay/client.go", "README.md"}, "", scope{})
	if err != nil {
		t.Fatal(err)
	}
	if len(lines) != 1 || !strings.HasPrefix(lines[0], "[team/01J9ZK3Q7R8M2V5X1B4N6D8F0A] Billing retries") || !strings.Contains(lines[0], "→ ctx get team/01J9ZK3Q7R8M2V5X1B4N6D8F0A") {
		t.Fatalf("route: %v", lines)
	}
}

func TestRouteIgnoresRepoOnlyRefs(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	// Entry D is active with only repo:rumbaw, so a regression that routes repo:/component: refs shows here.
	lines, _ := route(db, []string{"anything/at/all.txt", "packages/log/json.py"}, "", scope{})
	if len(lines) != 0 {
		t.Fatalf("repo-only refs must not route: %v", lines)
	}
}

func TestRouteDedupesAcrossFiles(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	lines, _ := route(db, []string{"src/pay/a.go", "src/pay/b.go"}, "", scope{})
	if len(lines) != 1 {
		t.Fatalf("expected one pointer, got %v", lines)
	}
}

func TestSourcesAndHowto(t *testing.T) {
	t.Setenv("HOME", t.TempDir()) // no personal sources
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	lines, err := sources(db)
	if err != nil || len(lines) != 2 || !strings.Contains(lines[0], "jira · team · declared") { // sorted by name
		t.Fatalf("sources: %v %v", err, lines)
	}
	h, err := howto(db, "jira")
	if err != nil || !strings.HasPrefix(h, "JQL:") {
		t.Fatalf("howto: %v %q", err, h)
	}
	if _, err := howto(db, "nope"); err == nil {
		t.Fatal("unknown source should error")
	}
}
