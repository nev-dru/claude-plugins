package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestStatusCountsReviewDue(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	out, manifest := buildFixture(t)
	db, m, err := openVerified(out, manifest)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	s := status(db, m, time.Date(2027, 6, 1, 0, 0, 0, 0, time.UTC), t.TempDir())
	if s.DocCount != 4 || s.ReviewDue != 2 { // A 2027-03-13 and C 2027-03-19 due; B is deprecated (no review); D 2027-09-21 not yet
		t.Fatalf("status: %+v", s)
	}
	if s.IndexAgeDays < 0 {
		t.Fatalf("age: %+v", s)
	}
}

func TestStatusMemoryLines(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	cwd := "/Users/x/dev/proj"
	dir := filepath.Join(home, ".claude", "projects", "-Users-x-dev-proj", "memory")
	os.MkdirAll(dir, 0o755)
	os.WriteFile(filepath.Join(dir, "MEMORY.md"), []byte("a\nb\nc\n"), 0o644)
	p, n := memoryFile(cwd)
	if n != 3 || !strings.HasSuffix(p, "MEMORY.md") {
		t.Fatalf("memoryFile: %s %d", p, n)
	}
	if _, n := memoryFile("/nope"); n != 0 {
		t.Fatal("missing memory file should count 0")
	}
}

func TestStatusNoIndexIsJSON(t *testing.T) {
	b := statusErrorJSON("no index found")
	var m map[string]any
	if json.Unmarshal(b, &m) != nil || m["error"] == nil {
		t.Fatalf("not a JSON error object: %s", b)
	}
}

// Claude Code's project slug replaces every non-alphanumeric character, not only slashes.
func TestMemoryFileSlugMatchesClaudeCode(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	dir := filepath.Join(home, ".claude", "projects", "-Users-x-dev-api-tests-app-web", "memory")
	os.MkdirAll(dir, 0o755)
	os.WriteFile(filepath.Join(dir, "MEMORY.md"), []byte("one\n"), 0o644)
	if _, n := memoryFile("/Users/x/dev/api_tests/app.web"); n != 1 {
		t.Fatalf("slug for _ and . wrong: lines=%d", n)
	}
}

// The mod's session pointer needs the active count and scopes to describe the hub in one line.
func TestStatusActiveAndScopes(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	out, manifest := buildFixture(t)
	db, m, _ := openVerified(out, manifest)
	defer db.Close()
	s := status(db, m, time.Date(2026, 10, 5, 0, 0, 0, 0, time.UTC), t.TempDir())
	if s.Active != 2 || s.Scopes["payments-api"] != 1 || s.Scopes["rumbaw"] != 1 { // A and D active; B deprecated, C disputed
		t.Fatalf("active=%d scopes=%v", s.Active, s.Scopes)
	}
}

func TestListGroupsTitlesByScope(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	text, err := list(db, false, scope{})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(text, "## team · payments-api") || !strings.Contains(text, "[team/01J9ZK3Q7R8M2V5X1B4N6D8F0A] Billing retries are not idempotent") {
		t.Fatalf("list:\n%s", text)
	}
	if strings.Contains(text, "Old retry rule") {
		t.Fatalf("deprecated entries belong only in --all:\n%s", text)
	}
	all, _ := list(db, true, scope{})
	if !strings.Contains(all, "Old retry rule") || !strings.Contains(all, "(deprecated)") {
		t.Fatalf("--all:\n%s", all)
	}
}

func nowForTest() time.Time { return time.Date(2026, 10, 5, 0, 0, 0, 0, time.UTC) }

// The pane's layer strip: L1 = standing instruction files in the repo (tokens ≈ bytes/2.5), L2 = rule files.
func TestStatusLayerSizes(t *testing.T) {
	out, manifest := buildFixture(t)
	db, m, _ := openVerified(out, manifest)
	defer db.Close()
	t.Setenv("HOME", t.TempDir())
	repo := t.TempDir()
	os.WriteFile(filepath.Join(repo, "AGENTS.md"), make([]byte, 4000), 0o644)
	os.WriteFile(filepath.Join(repo, "CLAUDE.md"), []byte("@AGENTS.md\n"), 0o644)
	os.MkdirAll(filepath.Join(repo, ".claude", "rules"), 0o755)
	for _, n := range []string{"ctx-core.md", "ctx-hitl.md", "team.md"} {
		os.WriteFile(filepath.Join(repo, ".claude", "rules", n), []byte("x"), 0o644)
	}
	s := status(db, m, nowForTest(), repo)
	if s.L1Tokens != 1605 || s.L2Rules != 3 { // 4000/2.5 + ceil(11/2.5)
		t.Fatalf("l1=%d l2=%d", s.L1Tokens, s.L2Rules)
	}
}

// The pane shows each instruction file and the personal layer: L1 (AGENTS.md, CLAUDE.md), the repo's
// CLAUDE.local.md, the global ~/.claude/CLAUDE.md, and counts of personal entries and mapped projects.
func TestStatusInstructionFilesAndPersonalCounts(t *testing.T) {
	personal := hubState{Hub: Hub{Name: "personal", Visibility: "private", Format: "builtin:ctx-personal"}, State: "ok", Fingerprint: "fp-p",
		Result: readResult{Notes: []Note{
			{Hub: "personal", ID: "01PERSONAL0000000000000000A", Kind: "preference", Title: "x", Status: "active"},
			{Hub: "personal", ID: "P-a", Kind: "project", Title: "a", Status: "active"},
			{Hub: "personal", ID: "P-b", Kind: "project", Title: "b", Status: "active"}}}}
	out, manifest := buildFixture(t, personal)
	db, m, _ := openVerified(out, manifest)
	defer db.Close()
	home := t.TempDir()
	t.Setenv("HOME", home)
	os.MkdirAll(filepath.Join(home, ".claude"), 0o755)
	os.WriteFile(filepath.Join(home, ".claude", "CLAUDE.md"), make([]byte, 250), 0o644)
	repo := t.TempDir()
	os.WriteFile(filepath.Join(repo, "AGENTS.md"), make([]byte, 500), 0o644)
	os.WriteFile(filepath.Join(repo, "CLAUDE.local.md"), make([]byte, 50), 0o644)
	s := status(db, m, nowForTest(), repo)
	if s.L1Tokens != 200 || s.LocalClaudeTokens != 20 || s.GlobalClaudeTokens != 100 || s.PersonalEntries != 1 || s.PersonalProjects != 2 {
		t.Fatalf("l1=%d local=%d global=%d entries=%d projects=%d", s.L1Tokens, s.LocalClaudeTokens, s.GlobalClaudeTokens, s.PersonalEntries, s.PersonalProjects)
	}
}

// The mod announces hub updates only when entries change, not on every build: status carries a
// fingerprint of the active entries' content.
func TestStatusEntriesHashTracksContentOnly(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	out1, man1 := buildFixture(t)
	out2, man2 := buildFixture(t) // same entries, different build id
	db1, m1, _ := openVerified(out1, man1)
	db2, m2, _ := openVerified(out2, man2)
	defer db1.Close()
	defer db2.Close()
	h1 := status(db1, m1, nowForTest(), t.TempDir()).EntriesHash
	h2 := status(db2, m2, nowForTest(), t.TempDir()).EntriesHash
	if h1 == "" || h1 != h2 {
		t.Fatalf("same entries must give the same hash: %q %q", h1, h2)
	}
}
