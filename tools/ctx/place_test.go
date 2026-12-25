package main

import (
	"database/sql"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const personalNoteText = "I run trails on Saturday mornings before nine and never schedule meetings then."

// placeFixture registers team (main), orbit (a team-visibility project hub with a HUB.md) and personal, and
// builds an index holding orbit's coverage and one personal note.
func placeFixture(t *testing.T) (*sql.DB, []Hub) {
	t.Helper()
	syncHome(t)
	orbitRoot := t.TempDir()
	writeFile(t, filepath.Join(orbitRoot, "HUB.md"), "---\nhub: orbit\ndescription: Orbit sync epic\napplies_to: [repo:orbit-sync, jira:ORB-*]\nnotes:\n  decision: { folder: decisions, file: \"{date}-{slug}.md\", require: [title, date, status] }\n---\n# Orbit\n\n## What belongs here\n- Orbit decisions\n")
	hubs := []Hub{
		{Name: "team", Format: "builtin:ctx-agent", Visibility: "team", Mode: "editable", Git: "file:///x", Confirm: "every-change"},
		{Name: "orbit", Format: "hub", Visibility: "team", Mode: "editable", Path: orbitRoot, Confirm: "every-change"},
		{Name: "personal", Format: "builtin:ctx-personal", Visibility: "private", Mode: "editable", Path: t.TempDir(), Confirm: "never"},
		{Name: "claude-memory", Format: "builtin:claude-memory", Visibility: "private", Mode: "read-only"},
	}
	orbit := hubState{Hub: hubs[1], Result: readResult{
		Notes:  []Note{{Hub: "orbit", ID: "ORB-OVERVIEW", Kind: "note", Title: "Orbit overview", Summary: "Sync engine retries and tombstones", Body: "Retry budget and tombstones for Orbit sync.", Status: "active", Scope: "orbit"}},
		Extras: hubExtras{Description: "Orbit sync epic", AppliesTo: []string{"repo:orbit-sync", "jira:ORB-*"}}}, Fingerprint: "fp-orbit", State: "ok"}
	idx, _ := buildFixture(t, orbit, privateHub("personal", Note{ID: "01M4B9ABCDEFGHJKMNPQRSTVW1", Kind: "preference", Title: "Weekend runs", Body: personalNoteText}))
	db, err := OpenIndex(idx)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	return db, hubs
}

func candidateFor(s itemSignals, hub string) *candidate {
	for i := range s.Candidates {
		if s.Candidates[i].Hub == hub {
			return &s.Candidates[i]
		}
	}
	return nil
}

func TestRefMatches(t *testing.T) {
	for _, c := range []struct {
		ref, pat string
		want     bool
	}{
		{"jira:ORB-412", "jira:ORB-*", true},
		{"jira:PAY-1", "jira:ORB-*", false},
		{"repo:orbit-sync", "repo:orbit-sync", true},
		{"repo:orbit", "repo:orbit-sync", false},
	} {
		if refMatches(c.ref, c.pat) != c.want {
			t.Errorf("%s ~ %s", c.ref, c.pat)
		}
	}
}

func TestSignalsMatchRefsAndPools(t *testing.T) {
	db, hubs := placeFixture(t)
	out, err := placeSignals(db, hubs, registryExtras{}, []PlaceItem{
		{Key: "3", Layer: "team", Title: "Retry budget is 7 attempts", Text: "Sync retries 7 times with full jitter.", Refs: []string{"jira:ORB-412"}, Origin: "conversation"},
		{Key: "6", Layer: "personal", Title: "Figma spacing tokens", Text: "Use 8 px steps."},
	}, placeEnv{Repo: "other"})
	if err != nil {
		t.Fatal(err)
	}
	if out.DefaultHub != "personal" || len(out.Items) != 2 {
		t.Fatalf("%+v", out)
	}
	it := out.Items[0]
	o := candidateFor(it, "orbit")
	if o == nil || len(o.AppliesTo) != 1 || o.AppliesTo[0] != "jira:ORB-412 matches jira:ORB-*" || o.Belongs != "- Orbit decisions" || o.Confirm != "every-change" {
		t.Fatalf("orbit candidate %+v", o)
	}
	if len(o.Similar) == 0 || o.Similar[0].Key != "orbit/ORB-OVERVIEW" {
		t.Fatalf("similar %+v", o.Similar)
	}
	if candidateFor(it, "claude-memory") != nil {
		t.Fatal("read-only hubs are never candidates")
	}
	if tm := candidateFor(it, "team"); tm == nil || tm.Belongs != "intake.md: L3 — Team hub" {
		t.Fatalf("team belongs %+v", tm)
	}
	if strings.Join(it.GuessPool, ",") != "orbit,team" || it.Fallback != "team" {
		t.Fatalf("team layer: pool %v fallback %q", it.GuessPool, it.Fallback)
	}
	if p := out.Items[1]; strings.Join(p.GuessPool, ",") != "personal" || p.Fallback != "personal" {
		t.Fatalf("personal layer: pool %v fallback %q", p.GuessPool, p.Fallback)
	}
}

func TestSignalsWidenFromPrivateOrigin(t *testing.T) {
	db, hubs := placeFixture(t)
	out, err := placeSignals(db, hubs, registryExtras{}, []PlaceItem{{Key: "5", Layer: "team", Title: "Weekend runs", Text: personalNoteText, Origin: "conversation"}}, placeEnv{})
	if err != nil {
		t.Fatal(err)
	}
	it := out.Items[0]
	if it.Origin != "personal/01M4B9ABCDEFGHJKMNPQRSTVW1" {
		t.Fatalf("origin is checked, not trusted: %q", it.Origin)
	}
	if !candidateFor(it, "team").Widens || !candidateFor(it, "orbit").Widens || candidateFor(it, "personal").Widens {
		t.Fatalf("widens: %+v", it.Candidates)
	}
}

func TestSignalsTeamOnlyLeaksNothingPrivate(t *testing.T) {
	db, hubs := placeFixture(t)
	out, err := placeSignals(db, hubs, registryExtras{}, []PlaceItem{{Key: "5", Layer: "team", Title: "Weekend runs", Text: personalNoteText}}, placeEnv{TeamOnly: true})
	if err != nil {
		t.Fatal(err)
	}
	b, _ := json.Marshal(out)
	s := string(b)
	if len(out.Items[0].Candidates) != 1 || out.Items[0].Candidates[0].Hub != "team" || out.Items[0].Origin != "private" {
		t.Fatalf("%s", s)
	}
	for _, leak := range []string{"personal/", "01M4B9ABCDEFGHJKMNPQRSTVW1", "orbit"} {
		if strings.Contains(s, leak) {
			t.Fatalf("team-only output contains %q: %s", leak, s)
		}
	}
}

func TestSignalsReadThisSession(t *testing.T) {
	db, hubs := placeFixture(t)
	t.Setenv("CLAUDE_CODE_SESSION_ID", "sess-1")
	logCall(map[string]any{"cmd": "search", "query": "q", "results": []string{"orbit/ORB-OVERVIEW"}})
	out, err := placeSignals(db, hubs, registryExtras{}, []PlaceItem{{Key: "1", Layer: "team", Title: "T", Text: "x"}}, placeEnv{Session: "sess-1"})
	if err != nil {
		t.Fatal(err)
	}
	if !candidateFor(out.Items[0], "orbit").ReadThisSession || candidateFor(out.Items[0], "team").ReadThisSession {
		t.Fatalf("%+v", out.Items[0].Candidates)
	}
}

func TestSignalsRejectBadItems(t *testing.T) {
	db, hubs := placeFixture(t)
	for _, it := range []PlaceItem{{Layer: "team", Title: "T"}, {Key: "1", Layer: "nope", Title: "T"}, {Key: "1", Layer: "team"}} {
		if _, err := placeSignals(db, hubs, registryExtras{}, []PlaceItem{it}, placeEnv{}); err == nil {
			t.Errorf("%+v accepted", it)
		}
	}
	if _, err := placeSignals(db, hubs, registryExtras{}, nil, placeEnv{}); err == nil {
		t.Error("an empty item list is an error")
	}
}

func TestPendingDirIsPrivate(t *testing.T) {
	syncHome(t)
	t.Setenv("CLAUDE_CODE_SESSION_ID", "")
	t.Setenv("CLAUDE_SESSION_ID", "")
	if placeSession() != "manual" {
		t.Fatal(placeSession())
	}
	t.Setenv("CLAUDE_CODE_SESSION_ID", "../../etc")
	if placeSession() != "manual" {
		t.Fatal("a session id that is not a plain name falls back to manual")
	}
	d, err := pendingDir("abc-1")
	if err != nil || !dirExists(d) {
		t.Fatal(err)
	}
	if st, _ := osStat(d); st.Mode().Perm() != 0o700 {
		t.Fatalf("mode %v", st.Mode().Perm())
	}
}

var osStat = os.Stat
