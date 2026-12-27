package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// The user's ruling these tests hold: a note is not duplicated across hubs, because one of the two goes stale.

func files(t *testing.T, dir string) []string {
	t.Helper()
	var out []string
	err := filepath.WalkDir(dir, func(p string, d os.DirEntry, err error) error {
		if err == nil && d.Name() == ".git" {
			return filepath.SkipDir
		}
		if err == nil && !d.IsDir() {
			out = append(out, p)
		}
		return err
	})
	if err != nil {
		t.Fatal(err)
	}
	return out
}

func TestARowForTwoHubsIsRefusedWithNothingWritten(t *testing.T) {
	fx := newApplyFx(t)
	fx.apply(t, PlanRow{Key: "1", Op: "new", Copies: []PlanCopy{teamCopy("Retry budget", "Seven.")}})
	fx.reindex(t)
	was := map[string]int{}
	for _, d := range []string{fx.teamDir, fx.orbitDir, fx.persDir} {
		was[d] = len(files(t, d))
	}
	fx.env.PendingDir = t.TempDir()
	key := "team/" + strings.TrimSuffix(filepath.Base(files(t, filepath.Join(fx.teamDir, "entries"))[0]), ".md")
	two := []PlanCopy{orbitCopy("Retry budget", "Nine."), teamCopy("Retry budget", "Nine.")}
	res := fx.apply(t,
		PlanRow{Key: "3", Op: "new", Picked: true, WidenOK: true, Copies: two},
		PlanRow{Key: "4", Op: "update", Target: key, Picked: true, Copies: two},
		PlanRow{Key: "5", Op: "supersede", Target: key, Picked: true, Copies: two},
		PlanRow{Key: "6", Op: "new", Copies: []PlanCopy{teamCopy("A", "a"), teamCopy("B", "b")}})
	want := []string{"row 3 has 2 copies (orbit, team)", "row 4 has 2 copies (orbit, team)", "row 5 has 2 copies (orbit, team)", "row 6 has 2 copies (team, team)"}
	if len(res.Refused) != len(want) || len(res.Written) != 0 {
		t.Fatalf("every row is refused: %+v", res)
	}
	for i, w := range want {
		if r := res.Refused[i].Reason; !strings.HasPrefix(r, w) || !strings.Contains(r, "pick one hub") {
			t.Errorf("the refusal names the row and says to pick one hub: %q", r)
		}
	}
	for d, n := range was {
		if got := files(t, d); len(got) != n {
			t.Errorf("a refused row writes nothing: %v", got)
		}
	}
	if got := files(t, fx.env.PendingDir); len(got) != 0 {
		t.Errorf("a refused row leaves nothing to commit: %v", got)
	}
	if b, _ := os.ReadFile(files(t, filepath.Join(fx.teamDir, "entries"))[0]); !strings.Contains(string(b), "Seven.") || strings.Contains(string(b), "deprecated") {
		t.Errorf("the note a refused row targets is as it was:\n%s", b)
	}
}

func TestAnUpdateOrADisputeStaysInTheHubThatHoldsTheNote(t *testing.T) {
	fx := newApplyFx(t)
	fx.apply(t, PlanRow{Key: "1", Op: "new", Copies: []PlanCopy{teamCopy("Retry budget", "Seven.")}})
	fx.reindex(t)
	key := "team/" + strings.TrimSuffix(filepath.Base(files(t, filepath.Join(fx.teamDir, "entries"))[0]), ".md")
	was := len(files(t, fx.orbitDir))
	for _, mode := range []string{"editable", "read-only"} { // the hub that holds the note
		fx.hubs[0].Mode = mode
		for _, op := range []string{"update", "dispute"} {
			res := fx.apply(t, PlanRow{Key: "2", Op: op, Target: key, Picked: true, Copies: []PlanCopy{orbitCopy("Retry budget", "Nine.")}})
			if len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "hub team") || len(res.Written) != 0 || len(files(t, fx.orbitDir)) != was {
				t.Errorf("%s of a note in %s hub team: a second note with the same id would go stale: %+v", op, mode, res)
			}
		}
	}
}

// linkedFx holds one note in orbit, team and personal as ctx 0.17.2 wrote it for a row that named the three hubs.
func linkedFx(t *testing.T) (fx orbitFx, id string) {
	t.Helper()
	id = "01MAWK3T5N8Q2R7V4X9ZB6D0FH"
	const line = "copy: 01MAWK3T5N8Q2R7V4X9ZF1G3JK:7538068d\n---\nSync clients stop after seven attempts and report the failure to the caller.\n"
	fx = orbitFx{newApplyFx(t), t}
	writeFile(t, filepath.Join(fx.orbitDir, "decisions", "2026-10-20-retry-budget-is-seven-attempts.md"),
		"---\nid: "+id+"\ntitle: Retry budget is seven attempts\ndate: \"2026-10-20\"\nstatus: active\n"+line)
	writeFile(t, filepath.Join(fx.teamDir, "entries", id+".md"),
		"---\nschema: kb/v1\nid: "+id+"\nkind: decision\ntitle: Retry budget is seven attempts\nsummary: Sync clients stop after seven attempts.\nstatus: active\nowners:\n    - team:sync\nsources:\n    - https://x/1\n"+line)
	writeFile(t, filepath.Join(fx.persDir, "entries", id+".md"),
		"---\nschema: kb/v1\nid: "+id+"\nkind: note\ntier: personal\ntitle: Retry budget is seven attempts\nsummary: The retry budget.\ndate: \"2026-10-20\"\n"+line)
	if err := saveHubs([]*Hub{&fx.hubs[0], &fx.hubs[1], &fx.hubs[2]}); err != nil {
		t.Fatal(err)
	}
	t.Chdir(fx.orbitDir)
	fx.index()
	return fx, id
}

func TestANoteAnEarlierVersionLinkedIsAnOrdinaryNote(t *testing.T) {
	fx, id := linkedFx(t)
	cards, _, err := searchAll(fx.db, fx.hubs, searchOpts{Query: "retry budget attempts"})
	if err != nil {
		t.Fatal(err)
	}
	found := map[string]bool{}
	for _, c := range cards {
		found[c.Key] = true
	}
	for _, hub := range []string{"orbit", "team", "personal"} {
		if !found[hub+"/"+id] {
			t.Errorf("search shows the note of hub %s: %v", hub, found)
		}
		if s, err := get(fx.db, hub+"/"+id, "", false, 1500); err != nil || !strings.Contains(s, "Sync clients stop after seven attempts and report the failure") {
			t.Errorf("ctx get reads the note of hub %s: %v\n%s", hub, err, s)
		}
	}
	if s, err := get(fx.db, id, "", false, 1500); err == nil || !strings.Contains(err.Error(), "orbit/"+id+", personal/"+id+", team/"+id) {
		t.Errorf("a bare id names every full key: %v\n%s", err, s)
	}

	gitIn(t, fx.orbitDir, "add", ".")
	gitIn(t, fx.orbitDir, "commit", "-q", "-m", "linked")
	fx.write(PlanRow{Key: "2", Op: "update", Target: "orbit/" + id,
		Copies: []PlanCopy{orbitCopy("Retry budget is nine attempts", "Sync clients stop after nine attempts.")}})
	file, key := fx.note("retry-budget")
	if fm, body := readFM(t, file); key != "orbit/"+id || fm["copy"] != nil || body != "Sync clients stop after nine attempts.\n" {
		t.Errorf("an update rewrites the note in place and drops the copy line: %v %q", fm, body)
	}
	if b, err := os.ReadFile(filepath.Join(fx.teamDir, "entries", id+".md")); err != nil || !strings.Contains(string(b), "stop after seven attempts and") {
		t.Errorf("the other hub's note is a note of its own: %v\n%s", err, b)
	}
}

// A copy line proves nothing about who said yes, so a note that carries one is judged like any other.
func TestACopyLineLetsNoPrivateTextThrough(t *testing.T) {
	fx, id := linkedFx(t)
	row := PlanRow{Key: "2", Op: "update", Target: "team/" + id, Copies: []PlanCopy{teamCopy("Retry budget is seven attempts", "Sync clients stop after seven attempts and report the failure to the caller.")}}
	if res := fx.apply(t, row); len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "widens from a private hub") {
		t.Errorf("an update that repeats the private note needs a yes: %+v", res)
	}
	note := filepath.Join("decisions", "2026-10-20-retry-budget-is-seven-attempts.md")
	if exit, out := fx.scan(note); exit != 1 || !strings.Contains(out, "private-origin") {
		t.Errorf("the scan before a commit stops it: %d %s", exit, out)
	}
	gitIn(t, fx.orbitDir, "add", ".")
	gitIn(t, fx.orbitDir, "commit", "-q", "-m", "linked")
	if exit, out := fx.scanPush(); exit != 1 || !strings.Contains(out, "private-origin") {
		t.Errorf("the scan before a push stops it: %d %s", exit, out)
	}
}
