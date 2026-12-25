package main

import (
	"strings"
	"testing"
	"time"
)

func TestCardsShowHubKeyAgeAndStale(t *testing.T) {
	old := cardNow
	cardNow = func() time.Time { return time.Date(2026, 10, 13, 9, 0, 0, 0, time.Local) }
	defer func() { cardNow = old }()
	c := Card{Key: "team/01J9ZK3Q7R", Kind: "decision", Title: "Queue workers own the retry loop", Scope: "agents",
		Date: "2026-09-22", Updated: "2026-09-22", Status: "active", StaleDays: 365, Summary: "s"}
	if got := renderCard(c); got != "[team/01J9ZK3Q7R] Queue workers own the retry loop  (decision · agents · 2026-09-22 · 3w)\ns" {
		t.Fatalf("card: %q", got)
	}
	v := Card{Key: "vault:Projects/x/notes/vpn-setup.md", Kind: "note", Title: "VPN setup", Display: "lab",
		Date: "2026-05-02", Updated: "2026-05-02", StaleDays: 90, Status: "active"}
	if got := renderCard(v); !strings.Contains(got, "(note · lab · 2026-05-02 · 5mo ⚠)") {
		t.Fatalf("stale card: %q", got)
	}
	if got := renderCard(Card{Key: "team/X", Title: "T", Kind: "convention", Status: "disputed"}); !strings.Contains(got, "\n⚠ disputed") {
		t.Fatalf("disputed: %q", got)
	}
}

func TestBareIDsAndPathsResolveAcrossHubs(t *testing.T) {
	dupe := hubState{Hub: Hub{Name: "payments", Visibility: "team", Format: "hub"}, Fingerprint: "fp-pay", State: "ok",
		Result: readResult{Notes: []Note{{Hub: "payments", ID: "01J9ZK3Q7R8M2V5X1B4N6D8F0D", Title: "Same id", Kind: "note", Status: "active"}}}}
	mine := privateHub("notes", Note{ID: "a.md", Adopted: true, Title: "Lab VPN", Kind: "note", Path: "/x/notes/a.md", Body: "connect first\n"})
	out, _ := buildFixture(t, dupe, mine)
	db, _ := OpenIndex(out)
	defer db.Close()
	if k, err := resolveKey(db, "01J9ZK3Q7R8M2V5X1B4N6D8F0A", false); err != nil || k != "team/01J9ZK3Q7R8M2V5X1B4N6D8F0A" {
		t.Fatalf("bare id: %q %v", k, err)
	}
	if _, err := resolveKey(db, "01J9ZK3Q7R8M2V5X1B4N6D8F0D", false); err == nil ||
		!strings.Contains(err.Error(), "payments/01J9ZK3Q7R8M2V5X1B4N6D8F0D") || !strings.Contains(err.Error(), "team/01J9ZK3Q7R8M2V5X1B4N6D8F0D") {
		t.Fatalf("an ambiguous id lists both keys: %v", err)
	}
	if k, _ := resolveKey(db, "/x/notes/a.md", false); k != "notes:a.md" {
		t.Fatalf("path: %q", k)
	}
	if s, err := get(db, "notes:a.md", "", false, 1500, false); err != nil || !strings.Contains(s, "connect first") {
		t.Fatalf("a note without headings shows its body: %v\n%s", err, s)
	}
}

func TestTeamOnlyHidesPrivateHubs(t *testing.T) {
	mine := privateHub("personal", Note{ID: "01PERSONAL0000000000000000A", Title: "Weekends are for trail running", Kind: "preference", Summary: "No meetings on Saturday mornings."})
	out, _ := buildFixture(t, mine)
	db, _ := OpenIndex(out)
	defer db.Close()
	if cards, _ := search(db, searchOpts{Query: "weekends trail running", Limit: 10}); len(cards) != 1 || cards[0].Key != "personal/01PERSONAL0000000000000000A" {
		t.Fatalf("private hubs are searchable normally: %+v", cards)
	}
	if cards, _ := search(db, searchOpts{Query: "weekends trail running", Limit: 10, Scope: scope{TeamOnly: true}}); len(cards) != 0 {
		t.Fatalf("team-only search returned private cards: %+v", cards)
	}
	if _, err := resolveKey(db, "01PERSONAL0000000000000000A", true); err == nil || !strings.Contains(err.Error(), "private hub") {
		t.Fatalf("team-only get: %v", err)
	}
	if text, _ := list(db, false, scope{TeamOnly: true}); strings.Contains(text, "Weekends") {
		t.Fatalf("team-only list:\n%s", text)
	}
	t.Setenv("CTX_NO_PERSONAL", "1")
	if !teamOnly() {
		t.Fatal("CTX_NO_PERSONAL still means team-only")
	}
}

func TestHubFilterLimitsSearchAndList(t *testing.T) {
	mine := privateHub("personal", Note{ID: "P1", Title: "Retry notes of my own", Kind: "note", Summary: "retries"})
	out, _ := buildFixture(t, mine)
	db, _ := OpenIndex(out)
	defer db.Close()
	if cards, _ := search(db, searchOpts{Query: "retries", Limit: 10, Scope: scope{Hubs: []string{"personal"}}}); len(cards) != 1 || cards[0].Hub != "personal" {
		t.Fatalf("--hub personal: %+v", cards)
	}
	if text, _ := list(db, false, scope{Hubs: []string{"personal"}}); !strings.Contains(text, "## personal · personal") || strings.Contains(text, "Billing") {
		t.Fatalf("list --hub:\n%s", text)
	}
}

func TestRouteNamesAHubThatCoversTheRepo(t *testing.T) {
	epic := hubState{Hub: Hub{Name: "payments-epic", Visibility: "team", Format: "hub"}, Fingerprint: "fp-e", State: "ok",
		Result: readResult{Extras: hubExtras{AppliesTo: []string{"repo:rumbaw"}},
			Notes: []Note{{Hub: "payments-epic", ID: "n1", Title: "Kickoff", Kind: "note", Status: "active"}}}}
	out, _ := buildFixture(t, epic)
	db, _ := OpenIndex(out)
	defer db.Close()
	lines, _ := route(db, []string{"README.md"}, "rumbaw", scope{})
	if len(lines) != 1 || !strings.HasPrefix(lines[0], "Hub payments-epic covers this repo (1 notes)") {
		t.Fatalf("route: %v", lines)
	}
	if lines, _ := route(db, []string{"README.md"}, "other", scope{}); len(lines) != 0 {
		t.Fatalf("another repo: %v", lines)
	}
}

func TestViewsComeOnlyFromTeamHubs(t *testing.T) {
	mine := privateHub("personal", Note{ID: "P1", Title: "Private thing", Kind: "note", AppliesTo: []string{"repo:rumbaw"}})
	out, _ := buildFixture(t, mine)
	db, _ := OpenIndex(out)
	defer db.Close()
	views, err := generateViews(db, "rumbaw")
	if err != nil {
		t.Fatal(err)
	}
	idx := views["docs/ctx/INDEX.md"]
	if strings.Contains(idx, "Private thing") || !strings.Contains(idx, "- [team/01J9ZK3Q7R8M2V5X1B4N6D8F0A] Billing retries are not idempotent — Retrying") {
		t.Fatalf("INDEX.md:\n%s", idx)
	}
	if r := views[".claude/rules/ctx-payments-api.md"]; !strings.Contains(r, "paths:\n  - \"src/pay/**\"\n") || !strings.Contains(r, "→ ctx get team/01J9ZK3Q7R8M2V5X1B4N6D8F0A") {
		t.Fatalf("rule:\n%s", r)
	}
}

func TestStatusListsHubs(t *testing.T) {
	mine := privateHub("personal", Note{ID: "P1", Title: "x", Kind: "note"})
	out, manifest := buildFixture(t, mine)
	db, m, _ := openVerified(out, manifest)
	defer db.Close()
	s := status(db, m, nowForTest(), t.TempDir())
	if len(s.Hubs) != 2 || s.Hubs[0].Name != "team" || s.Hubs[0].Active != 2 || s.Hubs[1].Name != "personal" || s.Hubs[1].Visibility != "private" || s.Hubs[1].Notes != 1 {
		t.Fatalf("hubs: %+v", s.Hubs)
	}
	if s.Active != 2 {
		t.Fatalf("top-level active counts team hubs only: %d", s.Active)
	}
}

func TestRegisteredHubShadowsSource(t *testing.T) {
	setupLocalSources(t)
	q := hubState{Hub: Hub{Name: "vex-docs", Visibility: "private", Format: "query"}, State: "query", Fingerprint: "query"}
	out, _ := buildFixture(t, q)
	db, _ := OpenIndex(out)
	defer db.Close()
	all, _ := loadAllSources(db)
	if _, ok := all["vex-docs"]; ok {
		t.Fatal("a hub of the same name replaces the source")
	}
}

func TestFeedbackAcceptsKeys(t *testing.T) {
	for _, ok := range []string{"team/01J9ZK3Q7R8M2V5X1B4N6D8F0A", "claude-memory:-x/memory/a.md", "01J9ZK3Q7R8M2V5X1B4N6D8F0A"} {
		if _, err := feedbackRecord(ok, "reused", ""); err != nil {
			t.Fatalf("%s: %v", ok, err)
		}
	}
	for _, bad := range []string{"source:Jira", "team/", "Team/x", "a b/c"} {
		if _, err := feedbackRecord(bad, "reused", ""); err == nil {
			t.Fatalf("%s accepted", bad)
		}
	}
	if normalizeKey("01J9ZK3Q7R8M2V5X1B4N6D8F0A") != "team/01J9ZK3Q7R8M2V5X1B4N6D8F0A" || normalizeKey("personal/P1") != "personal/P1" {
		t.Fatal("normalizeKey")
	}
}

// One bad note (a key two readers produce) never fails the whole index: the first wins, the other is counted skipped.
func TestDuplicateKeyNeverFailsTheBuild(t *testing.T) {
	dup := privateHub("notes", Note{ID: "a.md", Adopted: true, Title: "One", Kind: "note"}, Note{ID: "a.md", Adopted: true, Title: "Two", Kind: "note"})
	out, _ := buildFixture(t, dup)
	db, _ := OpenIndex(out)
	defer db.Close()
	var n, skipped int
	db.QueryRow(`SELECT count(*) FROM entries WHERE hub='notes'`).Scan(&n)
	db.QueryRow(`SELECT skipped FROM hubs WHERE name='notes'`).Scan(&skipped)
	if n != 1 || skipped != 1 {
		t.Fatalf("entries %d skipped %d", n, skipped)
	}
}

// Vault keys hold spaces; `ctx get vault:Area 19/My Note.md` (unquoted) must still name one key.
func TestRefArgJoinsAKeyWithSpaces(t *testing.T) {
	if got := refArg([]string{"vault:Area", "19/My", "Note.md"}); got != "vault:Area 19/My Note.md" {
		t.Fatalf("got %q", got)
	}
	n := Note{ID: "Area 19/My Note.md", Adopted: true, Title: "My note", Kind: "note", Body: "body text\n"}
	out, _ := buildFixture(t, privateHub("vault", n))
	db, _ := OpenIndex(out)
	defer db.Close()
	if s, err := get(db, refArg([]string{"vault:Area", "19/My", "Note.md"}), "", false, 1500, false); err != nil || !strings.Contains(s, "body text") {
		t.Fatalf("%v %s", err, s)
	}
}
