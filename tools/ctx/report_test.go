package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestReportSummarises(t *testing.T) {
	lines := []string{
		`{"cmd":"search","query":"retry","results":["A"],"tokens_returned":120}`,
		`{"cmd":"search","query":"kubernetes","results":[],"tokens_returned":20}`,
		`{"cmd":"get","id":"A","tokens_returned":300}`,
	}
	r := summarise(lines)
	if r.Calls["search"] != 2 || r.Calls["get"] != 1 {
		t.Fatalf("calls %v", r.Calls)
	}
	if len(r.ZeroResult) != 1 || r.ZeroResult[0] != "kubernetes" {
		t.Fatalf("zero %v", r.ZeroResult)
	}
}

func TestSummariseTallyPerEntryAndSource(t *testing.T) {
	lines := []string{
		`{"cmd":"route","ids":["A","B"],"session":"s1"}`,
		`{"cmd":"route","ids":["A"],"session":"s2"}`,
		`{"cmd":"search","query":"retry","results":["A","C"]}`,
		`{"cmd":"get","id":"A"}`,
		`{"cmd":"feedback","target":"A","verdict":"reused","note":"Idempotency-Key"}`,
		`{"cmd":"feedback","target":"C","verdict":"suspect","note":"exit 1"}`,
		`{"cmd":"howto","source":"jira"}`,
	}
	r := summarise(lines)
	a := r.Entries["A"]
	if a.Offered != 2 || a.Found != 1 || a.Used != 1 || a.Reused != 1 {
		t.Fatalf("A tally %+v", a)
	}
	if r.Entries["B"].Offered != 1 || r.Entries["C"].Suspect != 1 || r.Sources["jira"] != 1 {
		t.Fatalf("B/C/sources %+v %+v %v", r.Entries["B"], r.Entries["C"], r.Sources)
	}
	proven, ignored, suspect := rank(r)
	if len(proven) != 1 || proven[0] != "A" || len(suspect) != 1 || suspect[0] != "C" {
		t.Fatalf("rank proven=%v suspect=%v", proven, suspect)
	}
	if len(ignored) != 0 { // B is offered once: below the ≥3 threshold
		t.Fatalf("ignored = %v", ignored)
	}
}

func TestRankIgnoredNeedsThreeOffersAndNoUse(t *testing.T) {
	// three sessions each offered B once and nobody fetched it
	lines := []string{`{"cmd":"route","ids":["B"],"session":"s1"}`, `{"cmd":"route","ids":["B"],"session":"s2"}`, `{"cmd":"route","ids":["B"],"session":"s3"}`}
	_, ignored, _ := rank(summarise(lines))
	if len(ignored) != 1 || ignored[0] != "B" {
		t.Fatalf("ignored = %v", ignored)
	}
}

// ADR 0001, consequences: an old config that still carries auto_promote or review_model loses only those two
// settings. The file still loads and its other settings are read.
func TestOldConfigKeysAreIgnored(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	writeFile(t, configPath(), `{"auto_promote": true, "review_model": "haiku", "code_roots": ["/srv/code"]}`+"\n")
	c := loadConfig()
	if len(c.CodeRoots) != 1 || c.CodeRoots[0] != "/srv/code" || c.HubDir != "" {
		t.Fatalf("the settings that remain are read from an old config: %+v", c)
	}
}

// A pointer offered three times in one session is one offer; the mod routes on every Read of the same path.
func TestOfferedCountsOncePerSession(t *testing.T) {
	lines := []string{
		`{"cmd":"route","ids":["B"],"session":"s1"}`, `{"cmd":"route","ids":["B"],"session":"s1"}`, `{"cmd":"route","ids":["B"],"session":"s1"}`,
		`{"cmd":"route","ids":["B"],"session":"s2"}`,
	}
	r := summarise(lines)
	if r.Entries["B"].Offered != 2 {
		t.Fatalf("Offered = %d, want 2 (one per session)", r.Entries["B"].Offered)
	}
	if _, ignored, _ := rank(r); len(ignored) != 0 {
		t.Fatalf("two offers must not rank as ignored: %v", ignored)
	}
}

func TestSessionFilterRequiresASession(t *testing.T) {
	t.Setenv("CLAUDE_CODE_SESSION_ID", "")
	t.Setenv("CLAUDE_SESSION_ID", "")
	if _, err := sessionFilter("current"); err == nil {
		t.Fatal("--session current outside a session must error, not report everything")
	}
	t.Setenv("CLAUDE_CODE_SESSION_ID", "abc")
	if s, err := sessionFilter("current"); err != nil || s != "abc" {
		t.Fatalf("got %q %v", s, err)
	}
	if s, _ := sessionFilter(""); s != "" {
		t.Fatal("no flag means no filter")
	}
}

func TestReportJSONUsesSnakeCase(t *testing.T) {
	r := summarise([]string{`{"cmd":"get","id":"A"}`})
	if !strings.Contains(string(reportJSON(r)), `"used": 1`) {
		t.Fatalf("entry tally should serialise snake_case: %s", reportJSON(r))
	}
}

func TestConfigHubDir(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	// The published tool assumes no hub checkout: hub_dir is empty until the person sets it.
	if d := loadConfig().HubDir; d != "" {
		t.Fatalf("default hub dir %q", d)
	}
	writeFile(t, configPath(), `{"hub_dir": "/srv/hub"}`+"\n")
	if d := loadConfig().HubDir; d != "/srv/hub" {
		t.Fatalf("hub dir read from the config file: %q", d)
	}
}

func TestNewEntryWritesUnderDir(t *testing.T) {
	dir := t.TempDir()
	p, err := newEntry(dir, "gotcha", "A 'quoted' title")
	if err != nil || !strings.HasPrefix(p, filepath.Join(dir, "entries")) {
		t.Fatalf("path %q err %v", p, err)
	}
	b, _ := os.ReadFile(p)
	if !strings.Contains(string(b), "title: 'A ''quoted'' title'") {
		t.Fatalf("quote escaping:\n%s", b)
	}
}
