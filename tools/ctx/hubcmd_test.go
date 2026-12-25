// ctx/hubcmd_test.go
package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestHubAddPathDraftsAndAccepts(t *testing.T) {
	syncHome(t)
	vault := t.TempDir()
	writeFile(t, filepath.Join(vault, "decisions", "2026-10-01-a.md"), "---\ntitle: A\ndate: 2026-10-01\nstatus: active\n---\nSee [[2026-10-02-b]].\n")
	writeFile(t, filepath.Join(vault, "decisions", "2026-10-02-b.md"), "---\ntitle: B\ndate: 2026-10-02\nstatus: active\n---\n")
	writeFile(t, filepath.Join(vault, "notes", "c.md"), "---\ntitle: C\n---\n")
	if err := hubCommand([]string{"add", vault, "--name", "vault", "--editable"}); err != nil {
		t.Fatal(err)
	}
	hs, _ := loadHubs()
	if h := findHub(hs, "vault"); h == nil || h.Mode != "editable" || h.Format != "draft" {
		t.Fatalf("%+v", h)
	}
	draft, err := os.ReadFile(filepath.Join(hubsDir(), "vault.draft.HUB.md"))
	if err != nil {
		t.Fatal(err)
	}
	spec, err := parseHubSpec(string(draft))
	if err != nil {
		t.Fatalf("the draft must parse:\n%s\n%v", draft, err)
	}
	if p := spec.Notes["decision"]; p.Folder != "decisions" || p.File != "{date}-{slug}.md" || strings.Join(p.Require, ",") != "date,status,title" {
		t.Fatalf("decision pattern %+v\n%s", p, draft)
	}
	if spec.Links != "wikilink" || !indexKeys(t)["vault:notes/c.md"] {
		t.Fatalf("links %s; the new hub is searchable at once", spec.Links)
	}
	if err := hubCommand([]string{"draft", "vault", "--accept"}); err != nil {
		t.Fatal(err)
	}
	hs, _ = loadHubs()
	if findHub(hs, "vault").Format != "local" || !fileExists(filepath.Join(hubsDir(), "vault.HUB.md")) {
		t.Fatal("accept keeps the HUB.md locally and reads with it")
	}
	db, _ := OpenIndex(filepath.Join(indexDir(), "index.db"))
	defer db.Close()
	var kind string
	db.QueryRow(`SELECT kind FROM entries WHERE key='vault:decisions/2026-10-01-a.md'`).Scan(&kind)
	if kind != "decision" {
		t.Fatalf("the accepted HUB.md assigns kinds by folder, got %q", kind)
	}
}

func TestHubAddGitQueryAndSet(t *testing.T) {
	url, _ := gitOrigin(t, map[string]string{"HUB.md": "---\nhub: kb\naudience: llm\ndescription: Platform KB\n---\n# KB\n", "a.md": "# A\nText.\n"})
	syncHome(t)
	if err := hubCommand([]string{"add", url, "--name", "kb"}); err != nil {
		t.Fatal(err)
	}
	hs, _ := loadHubs()
	if r := findHub(hs, "kb").resolved(); r.Format != "hub" || r.Mode != "read-only" || r.Visibility != "team" {
		t.Fatalf("%+v", r)
	}
	if !indexKeys(t)["kb:a.md"] {
		t.Fatal("a cloned hub is indexed")
	}
	if err := hubCommand([]string{"add", url, "--name", "kb2", "--path", filepath.Join(hubsDir(), "kb")}); err == nil {
		t.Fatal("two hubs on one folder must be refused")
	}
	if err := hubCommand([]string{"add", "--query", "vex --db ~/x.db search --json {q}", "--map", "id=chunk_id,title=title", "--name", "docs"}); err != nil {
		t.Fatal(err)
	}
	if err := hubCommand([]string{"set", "kb", "visibility=private", "vectors=false", "confirm=before-sharing"}); err != nil {
		t.Fatal(err)
	}
	if err := hubCommand([]string{"set", "kb", "mode=sometimes"}); err == nil {
		t.Fatal("bad values are refused")
	}
	hs, _ = loadHubs()
	if r := findHub(hs, "kb").resolved(); r.Visibility != "private" || r.vectorsOn() || r.Confirm != "before-sharing" {
		t.Fatalf("%+v", r)
	}
	if findHub(hs, "docs").resolved().Format != "query" {
		t.Fatal("query hub")
	}
}

func TestHubRemoveCleansUpAndGuardsWork(t *testing.T) {
	url, _ := gitOrigin(t, map[string]string{"a.md": "# A\n"})
	at := filepath.Join(t.TempDir(), "mine")
	syncHome(t)
	if err := hubCommand([]string{"add", url, "--name", "mine", "--path", at, "--editable"}); err != nil {
		t.Fatal(err)
	}
	gitIn(t, at, "commit", "-q", "--allow-empty", "-m", "unpushed")
	if err := hubCommand([]string{"remove", "mine"}); err == nil || !strings.Contains(err.Error(), "unpushed") {
		t.Fatalf("unpushed work: %v", err)
	}
	if err := hubCommand([]string{"remove", "mine", "--force"}); err != nil {
		t.Fatal(err)
	}
	if !dirExists(at) {
		t.Fatal("a hub at the user's own path is never deleted")
	}
	for _, s := range []string{".notes.json", ".vex.db", ".draft.HUB.md"} {
		if fileExists(filepath.Join(hubsDir(), "mine"+s)) {
			t.Fatalf("%s left behind", s)
		}
	}
	if indexKeys(t)["mine:a.md"] {
		t.Fatal("a removed hub is still indexed")
	}
	if err := hubCommand([]string{"add", url, "--name", "managed"}); err != nil {
		t.Fatal(err)
	}
	if err := hubCommand([]string{"remove", "managed"}); err != nil || dirExists(filepath.Join(hubsDir(), "managed")) {
		t.Fatalf("a managed clone is deleted: %v", err)
	}
}

func TestHubAddRejectsUnknownFlagsAndMissingFolders(t *testing.T) {
	syncHome(t)
	for _, args := range [][]string{
		{"add", "--help"},
		{"add", "-h"},
		{"add", t.TempDir(), "--editabel"},
		{"add", filepath.Join(t.TempDir(), "nowhere")},
	} {
		if err := hubCommand(args); err == nil {
			t.Fatalf("%v must fail", args)
		}
	}
	hs, _ := loadHubs()
	for _, n := range []string{"help", "h", "nowhere"} {
		if findHub(hs, n) != nil {
			t.Fatalf("a bad add registered %s", n)
		}
	}
}
