// ctx/hubs_test.go
package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestHubDefaults(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	g := Hub{Name: "g", Git: "https://example.com/o/r"}.resolved()
	if g.Visibility != "team" || g.Confirm != "before-sharing" || g.vectorsOn() || g.Mode != "read-only" || g.Branch != "main" {
		t.Fatalf("git hub defaults: %+v", g)
	}
	tp := Hub{Name: "tp", Path: t.TempDir(), Visibility: "team"}.resolved()
	if tp.Confirm != "before-sharing" {
		t.Fatalf("team path hub confirm: %q", tp.Confirm)
	}
	if set := (Hub{Name: "s", Git: "https://example.com/o/s", Confirm: "every-change"}).resolved(); set.Confirm != "every-change" {
		t.Fatalf("an explicit confirm was overridden: %q", set.Confirm)
	}
	if g.Root() != filepath.Join(hubsDir(), "g") {
		t.Fatalf("managed clone root: %s", g.Root())
	}
	dir := t.TempDir()
	p := Hub{Name: "p", Path: dir}.resolved()
	if p.Visibility != "private" || p.Confirm != "never" || !p.vectorsOn() || p.Format != "draft" {
		t.Fatalf("path hub defaults: %+v", p)
	}
	os.WriteFile(filepath.Join(dir, "HUB.md"), []byte("---\nhub: p\n---\n"), 0o644)
	if f := (Hub{Name: "p", Path: dir}).resolved().Format; f != "hub" {
		t.Fatalf("a HUB.md at the root selects format hub, got %s", f)
	}
	if f := (Hub{Name: "m", Path: dir + "/*/memory"}).resolved().Format; f != "plain" {
		t.Fatalf("a glob without a format reads as plain, got %s", f)
	}
	q := Hub{Name: "q", Query: "vex search --json {q}", Map: map[string]string{"id": "chunk_id", "title": "title"}}.resolved()
	if q.Mode != "read-only" || q.Format != "query" || q.vectorsOn() || q.Timeout != "4s" {
		t.Fatalf("query hub defaults: %+v", q)
	}
}

func TestValidateHub(t *testing.T) {
	good := []Hub{
		{Name: "team", Git: "git@github.com:o/r.git"},
		{Name: "repo-docs", Format: "builtin:repo-docs"},
		{Name: "q", Query: "tool {q}", Map: map[string]string{"id": "id", "title": "t"}},
	}
	for _, h := range good {
		h := h
		if err := validateHub(&h); err != nil {
			t.Fatalf("%s: %v", h.Name, err)
		}
	}
	bad := []Hub{
		{Name: "Bad Name", Path: "/x"},
		{Name: "source", Path: "/x"},
		{Name: "x"},
		{Name: "x", Path: "/x", Query: "t {q}", Map: map[string]string{"id": "i", "title": "t"}},
		{Name: "x", Path: "/x", Mode: "write"},
		{Name: "x", Path: "/x", Confirm: "sometimes"},
		{Name: "x", Path: "/x", Format: "builtin:nope"},
		{Name: "x", Query: "t {q}", Mode: "editable", Map: map[string]string{"id": "i", "title": "t"}},
		{Name: "x", Query: "t {q}", Map: map[string]string{"id": "i"}},
		{Name: "x", Path: "/x", Timeout: "soon"},
	}
	for _, h := range bad {
		h := h
		if err := validateHub(&h); err == nil {
			t.Fatalf("accepted %+v", h)
		}
	}
}

func TestRootsExpandGlobs(t *testing.T) {
	base := t.TempDir()
	for _, d := range []string{"a/memory", "b/memory", "c"} {
		os.MkdirAll(filepath.Join(base, d), 0o755)
	}
	h := Hub{Name: "m", Path: base + "/*/memory"}
	roots := h.Roots()
	if len(roots) != 2 || !strings.HasSuffix(roots[0], "a/memory") || !strings.HasSuffix(roots[1], "b/memory") {
		t.Fatalf("roots: %v", roots)
	}
	if h.Root() != base {
		t.Fatalf("glob base: %s", h.Root())
	}
}

func TestFirstRunWritesRegistryWithQueryHubs(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	dir := filepath.Join(home, ".config", "ctx")
	os.MkdirAll(filepath.Join(dir, "howto"), 0o755)
	os.WriteFile(filepath.Join(dir, "sources.yaml"), []byte("claude-docs:\n  description: docs\n  kind: index\n  requires: vex\n  howto: howto/claude-docs.md\ncode-graph:\n  description: graph\n  kind: index\n  requires: codebase-memory-mcp\n"), 0o644)
	os.WriteFile(filepath.Join(dir, "howto", "claude-docs.md"), []byte("vex --db ~/docs/.vex.db search --limit 8 '<q>'\n"), 0o644)
	hs, err := loadHubs()
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, h := range hs {
		names = append(names, h.Name)
	}
	// The published tool names no repository of its own, so a first run without a configured hub checkout
	// registers no team hub.
	if got := strings.Join(names, ","); got != "claude-docs,claude-memory,personal,repo-docs" {
		t.Fatalf("hubs: %s", got)
	}
	cd := findHub(hs, "claude-docs")
	if cd.Query != "vex --db ~/docs/.vex.db search --json --limit 8 {q}" || cd.Get != "vex --db ~/docs/.vex.db search --json --chunk {id}" || cd.Map["id"] != "chunk_id" {
		t.Fatalf("query hub from a vex source: %+v", cd)
	}
	if !fileExists(hubsPath()) {
		t.Fatal("registry not written")
	}
	again, _ := loadHubs()
	if len(again) != len(hs) {
		t.Fatalf("reload: %d hubs", len(again))
	}
}

// A first run takes its team hub from the hub checkout the config names (hub_dir), never from an address
// built into ctx: the tool's source is public and carries no default repository.
func TestFirstRunTeamHubComesFromConfiguredCheckout(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	checkout := filepath.Join(home, "hubs", "team-notes")
	makeRepo(t, checkout, "git@gitlab.example.com:team/notes.git", "")
	if err := saveConfig(config{HubDir: checkout}); err != nil {
		t.Fatal(err)
	}
	hs, err := loadHubs()
	if err != nil {
		t.Fatal(err)
	}
	team := findHub(hs, "team")
	if team == nil || team.Git != "git@gitlab.example.com:team/notes.git" || team.Mode != "editable" || team.Format != "builtin:ctx-agent" {
		t.Fatalf("team hub: %+v", team)
	}
}

func TestSaveHubsRoundTrip(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	off := false
	in := []*Hub{{Name: "vault", Path: "~/Obsidian/Main", Mode: "editable", Vectors: &off, Exclude: []string{".trash/**"}}}
	if err := saveHubs(in); err != nil {
		t.Fatal(err)
	}
	out, err := loadHubs()
	if err != nil || len(out) != 1 || out[0].Path != "~/Obsidian/Main" || out[0].vectorsOn() || out[0].Exclude[0] != ".trash/**" {
		t.Fatalf("round trip: %v %+v", err, out)
	}
	if r := out[0].resolved(); r.Root() != expandHome("~/Obsidian/Main") {
		t.Fatalf("~ expands: %s", r.Root())
	}
}
