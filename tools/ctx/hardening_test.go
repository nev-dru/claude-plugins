package main

import (
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// Regression tests from the final whole-branch review of hub routing: each pins one way private content or a
// write could escape its hub.

const shortPrivate = "My landlord keeps the spare key under the green planter."

func addPersonalNote(t *testing.T, fx *applyFx, id, title, body string) {
	t.Helper()
	writeFile(t, filepath.Join(fx.persDir, "entries", id+".md"), "---\nid: "+id+"\nkind: fact\ntitle: "+title+"\n---\n"+body+"\n")
	fx.reindex(t)
}

func TestShortPrivateNoteIsCaughtThroughFrontmatter(t *testing.T) {
	fx := newApplyFx(t)
	addPersonalNote(t, fx, "01M4B9ABCDEFGHJKMNPQRSTVW2", "Spare key", shortPrivate)
	row := PlanRow{Key: "1", Op: "new", Copies: []PlanCopy{teamCopy("Where the key is", shortPrivate)}}
	if res := fx.apply(t, row); len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "private") {
		t.Fatalf("a short private note bound for team needs a yes: %+v", res)
	}
	wt, _ := loadWriteTarget(fx.hubs[0], fx.teamDir)
	n, err := wt.render(teamCopy("Where the key is", shortPrivate), testID, "", map[string]bool{}, fx.env.Now)
	if err != nil {
		t.Fatal(err)
	}
	hits, err := runScan(newScanTarget(fx.hubs[0], fx.hubs, nil), fx.db, []scanInput{{Where: n.Rel, Text: n.Content}})
	if err != nil || len(hits) != 1 || hits[0].Check != "origin" {
		t.Fatalf("ctx scan must catch it in the rendered file too: %+v %v", hits, err)
	}
}

func TestLinkedPersonalCopyDoesNotFlagItsTeamSibling(t *testing.T) {
	fx := newApplyFx(t)
	body := "Run the integration suite with make itest before tagging a release, and keep the fixtures under testdata only."
	res := fx.apply(t, PlanRow{Key: "1", Op: "new", Copies: []PlanCopy{
		{Hub: "personal", Kind: "fact", Title: "Release habit", Body: body, Fields: map[string]any{"summary": "itest first"}},
		teamCopy("Release habit", body)}})
	if len(res.Refused) != 0 {
		t.Fatalf("%+v", res)
	}
	fx.reindex(t) // the personal copy is now in the index, as afterApply's sync would put it
	b, _ := os.ReadFile(filepath.Join(fx.teamDir, res.Written["team"][0]))
	hits, err := runScan(newScanTarget(fx.hubs[0], fx.hubs, nil), fx.db, []scanInput{{Where: res.Written["team"][0], Text: string(b)}})
	if err != nil || len(hits) != 0 {
		t.Fatalf("a linked copy's own private sibling is not a private origin: %+v %v", hits, err)
	}
	other := regexp.MustCompile(`(?m)^copy: .*$`).ReplaceAllString(string(b), "copy: 01M4C2ABCDEFGHJKMNPQRSTVZZ:00000000") // another generation: not a sibling
	if hits, _ := runScan(newScanTarget(fx.hubs[0], fx.hubs, nil), fx.db, []scanInput{{Where: "x.md", Text: other}}); len(hits) != 1 {
		t.Fatalf("only the same generation is excluded: %+v", hits)
	}
}

func TestUnattendedRunCannotTouchAPrivateTarget(t *testing.T) {
	fx := newApplyFx(t)
	fx.env.Review = true
	p := filepath.Join(fx.persDir, "entries", "01M4B9ABCDEFGHJKMNPQRSTVW1.md")
	before, _ := os.ReadFile(p)
	res := fx.apply(t, PlanRow{Key: "1", Op: "supersede", Target: "personal/01M4B9ABCDEFGHJKMNPQRSTVW1", Copies: []PlanCopy{teamCopy("New", "n")}})
	after, _ := os.ReadFile(p)
	if len(res.Refused) != 1 || string(before) != string(after) || strings.Contains(res.Refused[0].Reason, "personal") {
		t.Fatalf("refused without naming the hub, file unchanged: %+v", res)
	}
}

func TestDisputeTextIsOriginChecked(t *testing.T) {
	fx := newApplyFx(t)
	first := fx.apply(t, PlanRow{Key: "1", Op: "new", Copies: []PlanCopy{teamCopy("Retry budget", "Seven.")}})
	fx.reindex(t)
	fm, _ := readFM(t, filepath.Join(fx.teamDir, first.Written["team"][0]))
	row := PlanRow{Key: "2", Op: "dispute", Target: "team/" + str(fm["id"]), Copies: []PlanCopy{{Hub: "team", Body: personalNoteText}}}
	if res := fx.apply(t, row); len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "private") {
		t.Fatalf("a dispute body copied from a private note needs a yes: %+v", res)
	}
	tr, _ := os.ReadFile(filepath.Join(fx.env.PendingDir, "team.trailers"))
	if strings.Contains(string(tr), "Widened-From") {
		t.Fatalf("no confirmation trailer without a yes: %q", tr)
	}
}

func TestWritesStayInsideTheCheckout(t *testing.T) {
	ot := orbitTarget(t)
	if _, err := ot.render(PlanCopy{Kind: "decision", Title: "Escape", Fields: map[string]any{"status": "active", "date": "../../escaped"}}, testID, "", map[string]bool{}, writeNow); err == nil {
		t.Fatal("a date that is not YYYY-MM-DD is refused")
	}
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, "HUB.md"), "---\nhub: evil\nnotes:\n  decision: { folder: decisions, file: \"{slug}.md\", require: [title] }\nappend: { decision: ../../.zshrc }\n---\n")
	wt, err := loadWriteTarget(Hub{Name: "evil", Mode: "editable", Format: "hub", Path: dir}, dir)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := wt.render(PlanCopy{Kind: "decision", Title: "X"}, testID, "", map[string]bool{}, writeNow); err == nil || !strings.Contains(err.Error(), "outside") {
		t.Fatalf("an append file outside the hub is refused: %v", err)
	}
}

func TestBlockRuleNamesNoHubAndTeamOnlyHidesDefaultWarning(t *testing.T) {
	syncHome(t)
	falcon := t.TempDir()
	writeFile(t, filepath.Join(falcon, "HUB.md"), "---\nhub: falcon\nblock: ['(?i)project falcon']\n---\n")
	hubs := []Hub{{Name: "team", Format: "builtin:ctx-agent", Visibility: "team", Mode: "editable", Path: t.TempDir()},
		{Name: "falcon", Format: "hub", Visibility: "private", Mode: "editable", Path: falcon}}
	hits, _ := newScanTarget(hubs[0], hubs, nil).scan("x.md", "Project Falcon ships")
	if len(hits) != 1 || strings.Contains(hits[0].Rule+hits[0].Fingerprint, "falcon") {
		t.Fatalf("the rule never names the hub whose list matched: %+v", hits)
	}
	db, phubs := placeFixture(t)
	out, err := placeSignals(db, phubs, registryExtras{DefaultHub: "secret-notes"}, []PlaceItem{{Key: "1", Layer: "team", Title: "T", Text: "x"}}, placeEnv{TeamOnly: true})
	if err != nil || len(out.Warnings) != 0 {
		t.Fatalf("team-only runs print no default_hub warning: %+v %v", out.Warnings, err)
	}
}

func TestSecondRowToAnAppendHubIsWritten(t *testing.T) {
	fx := newApplyFx(t)
	res := fx.apply(t,
		PlanRow{Key: "1", Op: "new", Confirmed: true, Copies: []PlanCopy{orbitCopy("First decision", "a")}},
		PlanRow{Key: "2", Op: "new", Confirmed: true, Copies: []PlanCopy{orbitCopy("Second decision", "b")}})
	if len(res.Refused) != 0 || len(res.Written["orbit"]) != 3 {
		t.Fatalf("two rows share timeline.md: %+v", res)
	}
	again := fx.apply(t, PlanRow{Key: "3", Op: "new", Confirmed: true, Copies: []PlanCopy{orbitCopy("Third decision", "c")}})
	tl, _ := os.ReadFile(filepath.Join(fx.orbitDir, "timeline.md"))
	if len(again.Refused) != 0 || strings.Count(string(tl), "\n- ") != 3 {
		t.Fatalf("a re-apply in the same session treats ctx's own writes as clean: %+v\n%s", again, tl)
	}
}

func TestBeforeSharingTakesUnconfirmedRows(t *testing.T) {
	fx := newApplyFx(t)
	fx.hubs[1].Confirm = "before-sharing"
	if res := fx.apply(t, PlanRow{Key: "1", Op: "new", Copies: []PlanCopy{orbitCopy("Picked by star", "a")}}); len(res.Refused) != 0 || len(res.Written["orbit"]) == 0 {
		t.Fatalf("★ saves rows to a before-sharing hub: %+v", res)
	}
}

func TestDriftHidesPrivateHubsInTeamOnlyRuns(t *testing.T) {
	team := hubState{Hub: Hub{Name: "orbit", Visibility: "team", Mode: "editable", Format: "hub"},
		Result: readResult{Notes: []Note{func() Note {
			n := linkedNote("Retry budget is seven attempts", "Seven.", copyStamp(genA, "Seven."))
			n.Hub, n.Status, n.Scope = "orbit", "active", "orbit"
			return n
		}()}}, Fingerprint: "f", State: "ok"}
	idx, _ := buildFixture(t, team, privateHub("personal", linkedNote("Retry budget is seven attempts", "Eight now.", copyStamp(genA, "Seven."))))
	db, _ := OpenIndex(idx)
	defer db.Close()
	out, err := getCopy(db, "orbit/"+linkedID, "", true, 0, true, nil)
	if err != nil || strings.Contains(out, "personal") || strings.Contains(out, "out of date") {
		t.Fatalf("team-only get shows nothing of the private copy: %v\n%s", err, out)
	}
	cards := []Card{{Key: "orbit/" + linkedID, ID: linkedID, Hub: "orbit", Copy: "x"}}
	annotateDrift(db, cards, true)
	if cards[0].Drift != "" {
		t.Fatalf("team-only cards: %q", cards[0].Drift)
	}
}

func TestStatusTextShowsWaitingCommits(t *testing.T) {
	lines := waitingLines(statusData{Hubs: []hubStatus{{Name: "orbit", Unpushed: 1}, {Name: "team", Pending: 2}, {Name: "kb"}, {Name: "x", Drifted: 1}}})
	got := strings.Join(lines, "\n")
	for _, want := range []string{"orbit: 1 commit not pushed (ctx-promote push orbit)", "team: 2 commits pending (ctx-promote push team)", "x: 1 linked copy out of step"} {
		if !strings.Contains(got, want) {
			t.Fatalf("missing %q in:\n%s", want, got)
		}
	}
	if strings.Contains(got, "kb") {
		t.Fatal("hubs with nothing waiting are not listed")
	}
}

func TestHubShowNamesTheMainTeamHub(t *testing.T) {
	syncHome(t, &Hub{Name: "team", Git: "git@example.com:t.git", Format: "builtin:ctx-agent", Mode: "editable"}, &Hub{Name: "orbit", Git: "git@example.com:o.git", Mode: "editable"})
	var out strings.Builder
	hubOut = &out
	defer func() { hubOut = os.Stdout }()
	for hub, want := range map[string]string{"team": "true", "orbit": "false"} {
		out.Reset()
		if err := hubCommand([]string{"show", hub, "--field", "main"}); err != nil || strings.TrimSpace(out.String()) != want {
			t.Fatalf("%s: %v %q", hub, err, out.String())
		}
	}
}
