package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestStatusDescribesHubsAndFiltersTeamOnly(t *testing.T) {
	syncHome(t)
	orbit := hubState{Hub: Hub{Name: "orbit", Visibility: "team", Mode: "editable", Format: "hub"},
		Result: readResult{Extras: hubExtras{Description: "Orbit sync epic", AppliesTo: []string{"jira:ORB-*"}}}, Fingerprint: "f", State: "ok"}
	idx, man := buildFixture(t, orbit, privateHub("personal"))
	db, _ := OpenIndex(idx)
	defer db.Close()
	m, _ := readManifest(man)
	s := status(db, m, time.Now(), t.TempDir())
	var o *hubStatus
	for i := range s.Hubs {
		if s.Hubs[i].Name == "orbit" {
			o = &s.Hubs[i]
		}
	}
	if o == nil || o.Description != "Orbit sync epic" || len(o.AppliesTo) != 1 {
		t.Fatalf("%+v", s.Hubs)
	}
	t.Setenv("CTX_VISIBILITY", "team")
	for _, h := range status(db, m, time.Now(), t.TempDir()).Hubs {
		if h.Visibility != "team" {
			t.Fatalf("team-only status lists private hub %s", h.Name)
		}
	}
}

func TestStatusCountsPendingAndUnpushed(t *testing.T) {
	url, work := gitOrigin(t, map[string]string{"a.md": "a\n"})
	syncHome(t, &Hub{Name: "vault", Git: url, Path: work, Mode: "editable"})
	gitIn(t, work, "branch", "-u", "origin/main")
	writeFile(t, filepath.Join(work, "b.md"), "b\n")
	gitIn(t, work, "add", ".")
	gitIn(t, work, "commit", "-q", "-m", "b")
	if n := unpushedCount(Hub{Name: "vault", Git: url, Path: work, Mode: "editable"}.resolved()); n != 1 {
		t.Fatalf("unpushed %d", n)
	}
	gitIn(t, work, "update-ref", "refs/ctx/pending/kb/20261020-1", "HEAD")
	if n := pendingCount(Hub{Name: "kb", Git: url, Mode: "editable"}, work); n != 1 {
		t.Fatalf("pending %d", n)
	}
}

func TestHubShow(t *testing.T) {
	syncHome(t, &Hub{Name: "orbit", Path: "/tmp/orbit-x", Git: "git@example.com:o.git", Mode: "editable"}, &Hub{Name: "kb", Git: "git@example.com:kb.git", Mode: "editable"})
	var out bytes.Buffer
	hubOut = &out
	defer func() { hubOut = os.Stdout }()
	if err := hubCommand([]string{"show", "orbit", "--field", "managed"}); err != nil || strings.TrimSpace(out.String()) != "false" {
		t.Fatalf("%v %q", err, out.String())
	}
	out.Reset()
	if err := hubCommand([]string{"show", "kb", "--json"}); err != nil {
		t.Fatal(err)
	}
	var m map[string]any
	json.Unmarshal(out.Bytes(), &m)
	if m["managed"] != true || m["branch"] != "main" || m["mode"] != "editable" || !strings.HasSuffix(str(m["root"]), filepath.Join("hubs", "kb")) {
		t.Fatalf("%v", m)
	}
	if err := hubCommand([]string{"show", "kb", "--field", "nope"}); err == nil {
		t.Fatal("unknown field")
	}
}

func TestHubDraftCommitAndSyncSwitch(t *testing.T) {
	_, work := gitOrigin(t, map[string]string{"notes/a.md": "---\ntitle: A\n---\n"})
	syncHome(t, &Hub{Name: "vault", Path: work, Mode: "editable", Format: "local"})
	writeFile(t, filepath.Join(hubsDir(), "vault.HUB.md"), "---\nhub: vault\nnotes:\n  note: { folder: notes, file: \"{slug}.md\", require: [title] }\n---\n# Vault\n")
	t.Setenv("CLAUDE_CODE_SESSION_ID", "s1")
	if err := hubCommand([]string{"draft", "vault", "--commit", work}); err != nil {
		t.Fatal(err)
	}
	if !fileExists(filepath.Join(work, "HUB.md")) {
		t.Fatal("HUB.md not written")
	}
	d, _ := pendingDir("s1")
	if man, _ := os.ReadFile(filepath.Join(d, "vault.manifest")); !strings.Contains(string(man), "HUB.md\tdraft\t0") {
		t.Fatalf("manifest %q", man)
	}
	if err := hubCommand([]string{"draft", "vault", "--commit", work}); err == nil {
		t.Fatal("an existing HUB.md is never overwritten")
	}
	hs, _ := loadHubs()
	if !promoteCommittedDrafts(hs) || findHub(hs, "vault").Format != "hub" || fileExists(filepath.Join(hubsDir(), "vault.HUB.md")) {
		t.Fatalf("sync switches to format hub once the hub holds a HUB.md: %+v", findHub(hs, "vault"))
	}
}

func TestCleanStalePending(t *testing.T) {
	syncHome(t)
	old, _ := pendingDir("old")
	fresh, _ := pendingDir("fresh")
	past := time.Now().Add(-8 * 24 * time.Hour)
	os.Chtimes(old, past, past)
	cleanStalePending(time.Now())
	if dirExists(old) || !dirExists(fresh) {
		t.Fatalf("old %v fresh %v", dirExists(old), dirExists(fresh))
	}
}
