package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Personal sources live in ~/.config/ctx/sources.yaml (never published); team sources come from the index.
// A source whose `requires` binary is not on PATH is listed as unavailable and left out of the pointer.
func setupLocalSources(t *testing.T) string {
	t.Helper()
	home := t.TempDir()
	t.Setenv("HOME", home)
	dir := filepath.Join(home, ".config", "ctx")
	os.MkdirAll(filepath.Join(dir, "howto"), 0o755)
	os.WriteFile(filepath.Join(dir, "sources.yaml"), []byte(`vex-docs:
  description: Claude Code and Anthropic docs (local vex index)
  kind: index
  query: natural
  requires: sh
  howto: howto/vex-docs.md
jira:
  description: my personal override must not replace the team entry
  kind: declared
ghost:
  description: a tool that is not installed
  kind: declared
  requires: definitely-not-a-real-binary-xyz
`), 0o644)
	os.WriteFile(filepath.Join(dir, "howto", "vex-docs.md"), []byte("vex --db X search 'q'\n"), 0o644)
	return home
}

func TestSourcesMergeTeamAndPersonal(t *testing.T) {
	setupLocalSources(t)
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	all, err := loadAllSources(db)
	if err != nil {
		t.Fatal(err)
	}
	if all["vex-docs"].Tier != "personal" || all["kb"].Tier != "team" || all["jira"].Tier != "team" {
		t.Fatalf("tiers: %+v", all)
	}
	if all["jira"].Description != "Issues" {
		t.Fatalf("a personal entry must not override a team entry: %+v", all["jira"])
	}
	if all["ghost"].Available || !all["vex-docs"].Available || !all["kb"].Available {
		t.Fatalf("availability: ghost=%v vex=%v kb=%v", all["ghost"].Available, all["vex-docs"].Available, all["kb"].Available)
	}
	lines, _ := sources(db)
	joined := strings.Join(lines, "\n")
	if !strings.Contains(joined, "vex-docs · personal · index") || !strings.Contains(joined, "ghost · personal · declared · not installed") {
		t.Fatalf("sources output:\n%s", joined)
	}
}

func TestHowtoReadsPersonalFiles(t *testing.T) {
	setupLocalSources(t)
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	h, err := howto(db, "vex-docs")
	if err != nil || !strings.HasPrefix(h, "vex --db X") {
		t.Fatalf("personal howto: %v %q", err, h)
	}
	if h, err := howto(db, "jira"); err != nil || !strings.HasPrefix(h, "JQL:") {
		t.Fatalf("team howto: %v %q", err, h)
	}
}

func TestStatusListsAvailableOtherSources(t *testing.T) {
	setupLocalSources(t)
	out, manifest := buildFixture(t)
	db, m, _ := openVerified(out, manifest)
	defer db.Close()
	s := status(db, m, nowForTest(), t.TempDir())
	names := map[string]string{}
	for _, src := range s.Sources {
		names[src.Name] = src.Tier
	}
	if names["vex-docs"] != "personal" || names["jira"] != "team" {
		t.Fatalf("status sources: %+v", s.Sources)
	}
	if _, ok := names["kb"]; ok {
		t.Fatal("the hub itself is not an 'other source'")
	}
	if _, ok := names["ghost"]; ok {
		t.Fatal("uninstalled sources stay out of the pointer")
	}
}

func TestFeedbackUsedOnlyForSources(t *testing.T) {
	if _, err := feedbackRecord("source:vex-docs", "used", ""); err != nil {
		t.Fatalf("source used: %v", err)
	}
	if _, err := feedbackRecord("01J9ZK3Q7R8M2V5X1B4N6D8F0A", "used", ""); err == nil {
		t.Fatal("entries are marked used by ctx get, not by feedback")
	}
}

func TestZeroResultSuggestsOtherSources(t *testing.T) {
	setupLocalSources(t)
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	msg := noResultsMessage(db)
	if !strings.Contains(msg, "vex-docs") || !strings.Contains(msg, "ctx howto") || strings.Contains(msg, "ghost") {
		t.Fatalf("zero-result message: %q", msg)
	}
}

// OR-matching nearly always returns weak hits, so the pointer to other sources rides on every result.
func TestSearchFooterNamesOtherSources(t *testing.T) {
	setupLocalSources(t)
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	if f := otherSourcesFooter(db); !strings.Contains(f, "vex-docs (Claude Code and Anthropic docs)") || !strings.Contains(f, "ctx howto <name> first") {
		t.Fatalf("footer: %q", f)
	}
	t.Setenv("HOME", t.TempDir())
	if f := otherSourcesFooter(db); strings.Contains(f, "vex-docs") {
		t.Fatalf("no personal sources, no personal names: %q", f)
	}
}
