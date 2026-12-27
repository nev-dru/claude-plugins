package main

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// The private notes these tests start from: one whose title a user may accept, one nobody accepts.
const (
	acceptedTitle = "Orbit and team: sync clients must send an Idempotency-Key on retries"
	keptTitle     = "Parking permits renew every March at reception"
	keptBody      = "Bring the car registration and last year's sticker, and expect to wait about twenty minutes in the queue there."
)

// orbitFx takes rows to the orbit hub as ctx-promote does: apply, the scan before the commit, the commit, and the
// scan before the push.
type orbitFx struct {
	*applyFx
	t *testing.T
}

func newOrbitFx(t *testing.T) orbitFx {
	fx := orbitFx{newApplyFx(t), t}
	addPersonalNote(t, fx.applyFx, "01M4B9ABCDEFGHJKMNPQRSTVW3", "Hub routing plan",
		"Task 12, live test. "+acceptedTitle+". Reply with linked copies. Then check that search shows one card and that both hubs hold a pending commit.")
	addPersonalNote(t, fx.applyFx, "01M4B9ABCDEFGHJKMNPQRSTVW4", keptTitle, keptBody)
	if err := saveHubs([]*Hub{&fx.hubs[1], &fx.hubs[2]}); err != nil {
		t.Fatal(err)
	}
	t.Chdir(fx.orbitDir)
	fx.index()
	return fx
}

// index reads the hubs again, as the sync that follows apply and publish does.
func (fx orbitFx) index() {
	fx.t.Helper()
	fx.reindex(fx.t)
	if _, err := syncHubs(syncOpts{}); err != nil {
		fx.t.Fatal(err)
	}
}

// write applies one row the user picked and indexes what it wrote.
func (fx orbitFx) write(r PlanRow) {
	fx.t.Helper()
	r.Picked = true
	if res := fx.apply(fx.t, r); len(res.Refused) != 0 {
		fx.t.Fatalf("apply writes the row: %+v", res.Refused)
	}
	fx.index()
}

func (fx orbitFx) scan(args ...string) (exit int, out string) {
	fx.t.Helper()
	var b bytes.Buffer
	scanOut = &b
	defer func() { scanOut = os.Stdout }()
	exit, err := scanCommand(append([]string{"--hub", "orbit"}, args...), "")
	if err != nil {
		fx.t.Fatal(err)
	}
	return exit, b.String()
}

// message writes the commit message file and returns it with the manifest's paths.
func (fx orbitFx) message(msg string) (file string, paths []string) {
	fx.t.Helper()
	trailers, _ := os.ReadFile(filepath.Join(fx.env.PendingDir, "orbit.trailers"))
	file = filepath.Join(fx.env.PendingDir, "orbit.message")
	writeFile(fx.t, file, msg+"\n\n"+string(trailers))
	manifest, err := os.ReadFile(filepath.Join(fx.env.PendingDir, "orbit.manifest"))
	if err != nil {
		fx.t.Fatal(err)
	}
	for _, l := range strings.Split(strings.TrimSpace(string(manifest)), "\n") {
		rel, _, _ := strings.Cut(l, "\t")
		paths = appendUnique(paths, rel)
	}
	return file, paths
}

func (fx orbitFx) scanCommit(msg string) (int, string) {
	fx.t.Helper()
	file, paths := fx.message(msg)
	return fx.scan(append([]string{"--manifest", filepath.Join(fx.env.PendingDir, "orbit.manifest"), "--text", file}, paths...)...)
}

func (fx orbitFx) commit(msg string) {
	fx.t.Helper()
	file, _ := fx.message(msg)
	gitIn(fx.t, fx.orbitDir, "add", ".")
	gitIn(fx.t, fx.orbitDir, "commit", "-q", "-F", file)
	os.Remove(filepath.Join(fx.env.PendingDir, "orbit.manifest"))
	os.Remove(filepath.Join(fx.env.PendingDir, "orbit.trailers"))
}

func (fx orbitFx) scanPush() (int, string) { return fx.scan("--range", fx.orbitDir) }

// lands: the scan before the commit and the one before the push both take what apply wrote.
func (fx orbitFx) lands(msg string) {
	fx.t.Helper()
	if exit, out := fx.scanCommit(msg); exit != 0 {
		fx.t.Fatalf("the commit is taken: %s", out)
	}
	fx.commit(msg)
	if exit, out := fx.scanPush(); exit != 0 {
		fx.t.Fatalf("the push is taken: %s", out)
	}
}

func (fx orbitFx) pushed() { fx.t.Helper(); gitIn(fx.t, fx.orbitDir, "push", "-q", "origin", "main") }

// note is the one decision whose file name holds part, and its key.
func (fx orbitFx) note(part string) (file, key string) {
	fx.t.Helper()
	found, _ := filepath.Glob(filepath.Join(fx.orbitDir, "decisions", "*"+part+"*.md"))
	if len(found) != 1 {
		fx.t.Fatalf("one note named %s: %v", part, found)
	}
	fm, _ := readFM(fx.t, found[0])
	return found[0], "orbit/" + str(fm["id"])
}

func bothCopies(title, body, privateBody string) []PlanCopy {
	return []PlanCopy{orbitCopy(title, body), {Hub: "personal", Kind: "note", Title: title, Body: privateBody, Fields: map[string]any{"summary": "as filed"}}}
}

func addToFile(t *testing.T, path, text string) {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	writeFile(t, path, string(b)+text)
}

// The personal copy of a row filed to two hubs is in the index before the commit, and the row's title stands in the
// timeline and the message as well as in the note.
func TestARowFiledToAPersonalAndATeamHubCanBeCommittedAndPushed(t *testing.T) {
	const (
		title  = "Release builds must run the integration suite twice before anyone tags them or moves the stable branch"
		body   = "The second run catches order bugs."
		secret = "Dana keeps the tagging password in the blue folder behind the second monitor."
	)
	fx := newOrbitFx(t)
	fx.write(PlanRow{Key: "7", Op: "new", Copies: bothCopies(title, body, body+" "+secret)})
	for name, msg := range map[string]string{
		"a line only the personal copy has": "promote: 1 notes — " + title + ". Dana keeps the tagging password in the blue folder",
		"another private title":             "promote: 2 notes — " + title + "; " + keptTitle,
	} {
		if exit, out := fx.scanCommit(msg); exit != 1 || !strings.Contains(out, "text orbit.message") {
			t.Errorf("%s in the message stops the commit: %d %s", name, exit, out)
		}
	}
	fx.lands("promote: 1 notes — " + title)

	// Still unpushed when both copies change: the personal hub then holds the newer generation only.
	_, key := fx.note("release-builds")
	fx.write(PlanRow{Key: "8", Op: "update", Target: key, WidenOK: true, Copies: bothCopies(title, body+" It takes nine minutes.", body+" It takes nine minutes.")})
	fx.lands("promote: 1 notes — " + title)
	fx.pushed()

	// Other words in both hubs need no yes, and the commit adds lines that carry no id.
	const newTitle = "Tagging waits for the nightly soak test"
	const newBody = "The soak test replaced the double run in May, because it finds the same order bugs and also the slow leaks that two short runs never showed."
	fx.write(PlanRow{Key: "9", Op: "update", Target: key, Copies: bothCopies(newTitle, newBody, newBody)})
	fx.lands("promote: 1 notes — " + newTitle)
}

// An edit of a note is judged by what it adds, not by private text the user let in earlier.
func TestAnEditIsJudgedByWhatItAddsToTheHub(t *testing.T) {
	const body = "Every retry carries the header, so a push that arrives twice is applied once."
	for _, c := range []struct {
		name, message string
		row           PlanRow
	}{
		{"dispute", "promote: 1 notes — dispute: " + acceptedTitle,
			PlanRow{Op: "dispute", Copies: []PlanCopy{{Hub: "orbit", Body: "The server drops the header since May."}}}},
		{"supersede", "promote: 1 notes — Retried pushes are matched by body hash",
			PlanRow{Op: "supersede", Copies: []PlanCopy{orbitCopy("Retried pushes are matched by body hash", "The header was dropped in May.")}}},
	} {
		t.Run(c.name, func(t *testing.T) {
			fx := newOrbitFx(t)
			fx.write(PlanRow{Key: "3", Op: "new", WidenOK: true, Copies: []PlanCopy{orbitCopy(acceptedTitle, body)}})
			fx.lands("promote: 1 notes — " + acceptedTitle)
			fx.pushed()
			file, key := fx.note("orbit-and-team")
			c.row.Key, c.row.Target = "9", key
			fx.write(c.row)
			before, err := os.ReadFile(file)
			if err != nil {
				t.Fatal(err)
			}
			addToFile(t, file, "\n"+keptTitle+". "+keptBody+"\n")
			if exit, out := fx.scanCommit(c.message); exit != 1 || !strings.Contains(out, "orbit-and-team") {
				t.Fatalf("private text that enters the note after apply stops the commit: %d %s", exit, out)
			}
			writeFile(t, file, string(before))
			fx.lands(c.message)

			addToFile(t, file, "\n"+keptTitle+". "+keptBody+"\n")
			gitIn(t, fx.orbitDir, "commit", "-qam", "edit by hand")
			if exit, out := fx.scanPush(); exit != 1 || !strings.Contains(out, "orbit-and-team") {
				t.Fatalf("private text committed with plain git stops the push: %d %s", exit, out)
			}
		})
	}
}

// ctx scan reads only what a commit adds, so apply asks about a copied line there too, however much of the note's
// own text stands around it. Without the question the row is written, and then neither commit nor push takes it.
func TestApplyAsksAboutAPrivateLineALongNoteHides(t *testing.T) {
	long := strings.Repeat("Each step of the sync release has an owner on the rota and a check that the next step waits for. ", 6)
	fx := newOrbitFx(t)
	fx.write(PlanRow{Key: "1", Op: "new", Copies: []PlanCopy{orbitCopy("Sync release steps", long)}})
	fx.lands("promote: 1 notes — Sync release steps")
	fx.pushed()
	_, key := fx.note("sync-release")
	added := strings.TrimSpace(long) + "\n\n" + keptTitle + "."
	quote := "No.\n\n" + strings.TrimSpace(long) + "\n\n" + keptTitle + ". Bring the car registration and last year's."
	for _, r := range []PlanRow{
		{Key: "2", Op: "update", Target: key, Picked: true, Copies: []PlanCopy{orbitCopy("Sync release steps", added)}},
		{Key: "3", Op: "dispute", Target: key, Picked: true, Copies: []PlanCopy{{Hub: "orbit", Body: quote}}},
	} {
		if res := fx.apply(t, r); len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "widens from a private hub") {
			t.Errorf("%s needs a yes: %+v", r.Op, res)
		}
	}
	fx.write(PlanRow{Key: "2", Op: "update", Target: key, WidenOK: true, Copies: []PlanCopy{orbitCopy("Sync release steps", added)}})
	fx.lands("promote: 1 notes — Sync release steps")
}

// A push reads a note as its commit has it, wherever git's diff puts the note's name.
func TestAPushFindsTheNoteAMovedOrOddlyNamedFileHolds(t *testing.T) {
	fx := newOrbitFx(t)
	fx.write(PlanRow{Key: "3", Op: "new", WidenOK: true, Copies: []PlanCopy{orbitCopy(acceptedTitle, "Every retry carries the header.")}})
	fx.lands("promote: 1 notes — " + acceptedTitle)
	fx.pushed()
	file, _ := fx.note("orbit-and-team")
	moved := filepath.Join(fx.orbitDir, "décisions prises", filepath.Base(file))
	if err := os.MkdirAll(filepath.Dir(moved), 0o755); err != nil {
		t.Fatal(err)
	}
	gitIn(t, fx.orbitDir, "mv", file, moved)
	addToFile(t, moved, "\nChecked again in June.\n")
	gitIn(t, fx.orbitDir, "commit", "-qam", "Move the note: "+acceptedTitle)
	if exit, out := fx.scanPush(); exit != 0 {
		t.Fatalf("a moved note adds only its new line: %s", out)
	}
	addToFile(t, moved, "\n"+keptTitle+".\n")
	gitIn(t, fx.orbitDir, "commit", "-qam", "Add a line")
	if exit, out := fx.scanPush(); exit != 1 || !strings.Contains(out, "décisions prises") {
		t.Fatalf("a private line added to it stops the push: %d %s", exit, out)
	}
}

// A line of text that starts with "++" or "--" looks like a file header in a diff.
func TestAPushScansTextThatLooksLikeADiffHeader(t *testing.T) {
	fx := newOrbitFx(t)
	writeFile(t, filepath.Join(fx.orbitDir, "notes.md"), "-- /dev/null\n")
	gitIn(t, fx.orbitDir, "add", ".")
	gitIn(t, fx.orbitDir, "commit", "-qm", "notes")
	fx.pushed()
	writeFile(t, filepath.Join(fx.orbitDir, "notes.md"), "++ /dev/null\nkey=fake_abcd1234\n")
	gitIn(t, fx.orbitDir, "commit", "-qam", "more notes")
	if exit, out := fx.scanPush(); exit != 1 || !strings.Contains(out, "fake-key") {
		t.Fatalf("the secret after the line is found: %d %s", exit, out)
	}
}
