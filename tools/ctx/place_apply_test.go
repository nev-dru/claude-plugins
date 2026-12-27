package main

import (
	"database/sql"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
)

// regexScanner stands in for Betterleaks: it flags fake_ followed by 8 letters or digits.
type regexScanner struct{}

var fakeKeyRe = regexp.MustCompile(`fake_[a-z0-9]{8}`)

func (regexScanner) Find(text string) ([]secretFinding, error) {
	var out []secretFinding
	for _, m := range fakeKeyRe.FindAllString(text, -1) {
		out = append(out, secretFinding{Rule: "fake-key", Match: m})
	}
	return out, nil
}

func useFakeScanner(t *testing.T) {
	old := newSecretScanner
	newSecretScanner = func() (secretScanner, error) { return regexScanner{}, nil }
	resetSecretScanner()
	oldAfter := afterApply
	afterApply = func([]string) {}
	t.Cleanup(func() { newSecretScanner = old; resetSecretScanner(); afterApply = oldAfter })
}

type applyFx struct {
	db                         *sql.DB
	hubs                       []Hub
	teamDir, orbitDir, persDir string
	env                        applyEnv
}

const orbitHubMD = "---\nhub: orbit\nlinks: wikilink\nnotes:\n  decision: { folder: decisions, file: \"{date}-{slug}.md\", require: [title, date, status] }\nappend: { decision: timeline.md }\n---\n# Orbit\n"

// newApplyFx: team (ctx-agent at a plain folder), orbit (a git checkout the user works in, every-change),
// personal (private, no git, holding one note), kb (a managed clone), and an index read from those folders.
func newApplyFx(t *testing.T) *applyFx {
	t.Helper()
	useFakeScanner(t)
	syncHome(t)
	fx := &applyFx{teamDir: t.TempDir(), persDir: t.TempDir()}
	writeFile(t, filepath.Join(fx.teamDir, "kinds.yaml"), "decision: {label: decision, review_days: 365, required: [sources]}\n")
	_, fx.orbitDir = gitOrigin(t, map[string]string{"HUB.md": orbitHubMD, "timeline.md": "# Timeline\n"})
	writeFile(t, filepath.Join(fx.persDir, "entries", "01M4B9ABCDEFGHJKMNPQRSTVW1.md"),
		"---\nid: 01M4B9ABCDEFGHJKMNPQRSTVW1\nkind: preference\ntitle: Weekend runs\n---\n"+personalNoteText+"\n")
	fx.hubs = []Hub{
		{Name: "team", Format: "builtin:ctx-agent", Visibility: "team", Mode: "editable", Path: fx.teamDir, Confirm: "never", Branch: "main"},
		{Name: "orbit", Format: "hub", Visibility: "team", Mode: "editable", Path: fx.orbitDir, Confirm: "every-change", Branch: "main"},
		{Name: "personal", Format: "builtin:ctx-personal", Visibility: "private", Mode: "editable", Path: fx.persDir, Confirm: "never"},
		{Name: "kb", Format: "builtin:ctx-agent", Visibility: "team", Mode: "editable", Git: "file:///nowhere", Confirm: "never", Branch: "main"},
	}
	fx.reindex(t)
	fx.env = applyEnv{PendingDir: t.TempDir(), Dirs: map[string]string{}, Now: time.Date(2026, 10, 20, 9, 0, 0, 0, time.Local)}
	return fx
}

func (fx *applyFx) reindex(t *testing.T) {
	t.Helper()
	var states []hubState
	for _, h := range fx.hubs[:3] {
		states = append(states, hubState{Hub: h, Result: readHub(h), Fingerprint: "fp", State: "ok"})
	}
	dir := t.TempDir()
	if _, err := writeIndex(dir, states); err != nil {
		t.Fatal(err)
	}
	if fx.db != nil {
		fx.db.Close()
	}
	db, err := OpenIndex(filepath.Join(dir, "index.db"))
	if err != nil {
		t.Fatal(err)
	}
	fx.db = db
	t.Cleanup(func() { db.Close() })
}

func (fx *applyFx) apply(t *testing.T, rows ...PlanRow) applyResult {
	t.Helper()
	res, err := placeApply(fx.db, fx.hubs, registryExtras{}, rows, fx.env)
	if err != nil {
		t.Fatal(err)
	}
	return res
}

func teamCopy(title, body string) PlanCopy {
	return PlanCopy{Hub: "team", Kind: "decision", Title: title, Body: body,
		Fields: map[string]any{"summary": "Summary of " + title, "owners": []any{"team:rumba"}, "sources": []any{"https://x/1"}}}
}

func orbitCopy(title, body string) PlanCopy {
	return PlanCopy{Hub: "orbit", Kind: "decision", Title: title, Body: body, Fields: map[string]any{"status": "active"}}
}

func readFM(t *testing.T, p string) (map[string]any, string) {
	t.Helper()
	b, err := os.ReadFile(p)
	if err != nil {
		t.Fatal(err)
	}
	fm, body, ok := parseFrontmatter(string(b))
	if !ok {
		t.Fatalf("%s: bad frontmatter", p)
	}
	return fm, body
}

func TestApplyWritesEachHubInItsFormat(t *testing.T) {
	fx := newApplyFx(t)
	res := fx.apply(t, PlanRow{Key: "3", Op: "new", Picked: true, Copies: []PlanCopy{
		orbitCopy("Retry budget is 7 attempts", "Full jitter, capped at 90 s."),
		teamCopy("Orbit sync retries 7 times", "Retry budget for sync pushes."),
	}})
	if len(res.Refused) != 0 || len(res.Written["orbit"]) != 2 || len(res.Written["team"]) != 1 {
		t.Fatalf("%+v", res)
	}
	ofm, obody := readFM(t, filepath.Join(fx.orbitDir, "decisions", "2026-10-20-retry-budget-is-7-attempts.md"))
	tfm, tbody := readFM(t, filepath.Join(fx.teamDir, res.Written["team"][0]))
	if ofm["id"] != tfm["id"] {
		t.Fatalf("linked copies share one id: %v %v", ofm["id"], tfm["id"])
	}
	og, oh, ok1 := parseCopyStamp(str(ofm["copy"]))
	tg, th, ok2 := parseCopyStamp(str(tfm["copy"]))
	if !ok1 || !ok2 || og != tg || oh != bodyHash(obody) || th != bodyHash(tbody) {
		t.Fatalf("one generation, each copy's own body hash: %v %v", ofm["copy"], tfm["copy"])
	}
	tl, _ := os.ReadFile(filepath.Join(fx.orbitDir, "timeline.md"))
	if !strings.Contains(string(tl), "- 2026-10-20 [[2026-10-20-retry-budget-is-7-attempts]] Retry budget is 7 attempts") {
		t.Fatalf("timeline: %s", tl)
	}
	man, _ := os.ReadFile(filepath.Join(fx.env.PendingDir, "orbit.manifest"))
	if !strings.Contains(string(man), filepath.Join("decisions", "2026-10-20-retry-budget-is-7-attempts.md")+"\t3\t0") || !strings.Contains(string(man), "timeline.md\t3\t0") {
		t.Fatalf("manifest: %q", man)
	}
	one := fx.apply(t, PlanRow{Key: "4", Op: "new", Copies: []PlanCopy{{Hub: "personal", Kind: "fact", Title: "Uses a standing desk", Body: "Since 2026.", Fields: map[string]any{"summary": "Standing desk."}}}})
	pfm, _ := readFM(t, filepath.Join(fx.persDir, one.Written["personal"][0]))
	if _, has := pfm["copy"]; has {
		t.Fatal("a single copy carries no copy stamp")
	}
}

func TestApplyClearsHitsOnlyByAllowOrRedact(t *testing.T) {
	fx := newApplyFx(t)
	row := PlanRow{Key: "7", Op: "new", Copies: []PlanCopy{teamCopy("Token rotation", "Rotate fake_abcd1234 monthly.")}}
	res := fx.apply(t, row)
	if len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "fake-key") || len(res.Written["team"]) != 0 {
		t.Fatalf("an uncleared secret refuses the row: %+v", res)
	}
	fp := hitFingerprint("fake-key", "fake_abcd1234")
	allowed := row
	allowed.Allows = []PlanAllow{{Fingerprint: fp, Reason: "test fixture key"}}
	res = fx.apply(t, allowed)
	tr, _ := os.ReadFile(filepath.Join(fx.env.PendingDir, "team.trailers"))
	if len(res.Written["team"]) != 1 || !strings.Contains(string(tr), "Scan-Allowed: "+fp+" — test fixture key") {
		t.Fatalf("allow: %+v trailers %q", res, tr)
	}
	redacted := PlanRow{Key: "8", Op: "new", Redact: []string{fp}, Copies: []PlanCopy{teamCopy("Token rotation 2", "Rotate fake_abcd1234 monthly.")}}
	res = fx.apply(t, redacted)
	b, _ := os.ReadFile(filepath.Join(fx.teamDir, res.Written["team"][0]))
	if strings.Contains(string(b), "fake_abcd1234") || !strings.Contains(string(b), "<redacted>") {
		t.Fatalf("redact: %s", b)
	}
	other := PlanRow{Key: "9", Op: "new", Allows: allowed.Allows, Copies: []PlanCopy{teamCopy("Other", "Use fake_zzzz9999.")}}
	if res := fx.apply(t, other); len(res.Refused) != 1 {
		t.Fatal("an allow clears its own match only")
	}
}

// ADR 0001, consequences: the one "confirmed" flag became two. A pick takes a row into a hub that confirms every
// change; only a yes to widening moves a private note's text into a team hub. Neither stands in for the other.
func TestApplyKeepsThePickAndTheWidenYesApart(t *testing.T) {
	fx := newApplyFx(t)
	widen := PlanRow{Key: "5", Op: "new", Copies: []PlanCopy{teamCopy("Weekend runs", personalNoteText)}}
	if res := fx.apply(t, widen); len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "private") {
		t.Fatalf("%+v", res)
	}
	widen.Picked = true
	if res := fx.apply(t, widen); len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "private") || len(res.Written) != 0 {
		t.Fatalf("a pick is not a yes to widening: %+v", res)
	}
	widen.Picked, widen.WidenOK = false, true
	res := fx.apply(t, widen)
	tr, _ := os.ReadFile(filepath.Join(fx.env.PendingDir, "team.trailers"))
	man, _ := os.ReadFile(filepath.Join(fx.env.PendingDir, "team.manifest"))
	if len(res.Written["team"]) != 1 || !strings.Contains(string(tr), "Widened-From: private (confirmed)") || !strings.Contains(string(man), "\t5\t1") {
		t.Fatalf("%+v %q %q", res, tr, man)
	}
	if strings.Contains(string(tr), "personal") {
		t.Fatal("trailers never name a private hub")
	}
	pick := PlanRow{Key: "8", Op: "new", Copies: []PlanCopy{orbitCopy("Release checklist owner", "Dana owns it.")}}
	if res := fx.apply(t, pick); len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "every-change") {
		t.Fatalf("%+v", res)
	}
	pick.WidenOK = true
	if res := fx.apply(t, pick); len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "every-change") || len(res.Written) != 0 {
		t.Fatalf("a yes to widening is not a pick: %+v", res)
	}
	pick.WidenOK, pick.Picked = false, true
	if res := fx.apply(t, pick); len(res.Written["orbit"]) == 0 {
		t.Fatalf("%+v", res)
	}
}

// From the hub-routing live test: the list showed a row unflagged and apply then refused it as widening, because
// signals read title and text as one text and apply read the title alone. For the same words both give one answer.
func TestSignalsAndApplyAgreeOnWidening(t *testing.T) {
	fx := newApplyFx(t)
	addPersonalNote(t, fx, "01M4B9ABCDEFGHJKMNPQRSTVW3", "Hub routing plan",
		"Task 12, live test. Orbit and team: sync clients must send an Idempotency-Key on retries. Reply with linked copies. Then check that search shows one card and that both hubs hold a pending commit.")
	const plainTitle, plainSummary, plainText = "Retry budget is 7 attempts", "Sync pushes stop after 7 tries.", "Full jitter, capped at 90 s."
	for _, c := range []struct {
		name, title, summary, text, origin string
		widens                             bool
	}{
		{"only the title is copied", "Sync clients send an Idempotency-Key on retries", plainSummary,
			"Sync clients must send an Idempotency-Key header on every retry, so a retried push is not applied twice. The retry policy itself is in the retry budget note.", "conversation", true},
		{"only the summary is copied", plainTitle, personalNoteText, plainText, "conversation", true},
		{"reworded, but taken from a private note", plainTitle, plainSummary, plainText, "personal/01M4B9ABCDEFGHJKMNPQRSTVW1", true},
		{"nothing is copied", plainTitle, plainSummary, plainText, "conversation", false},
	} {
		t.Run(c.name, func(t *testing.T) {
			out, err := placeSignals(fx.db, fx.hubs, registryExtras{}, []PlaceItem{{Key: "3", Layer: "team", Title: c.title, Summary: c.summary, Text: c.text, Origin: c.origin}}, placeEnv{})
			if err != nil {
				t.Fatal(err)
			}
			if got := candidateFor(out.Items[0], "team").Widens; got != c.widens {
				t.Errorf("signals: widens %v, want %v", got, c.widens)
			}
			cp := teamCopy(c.title, c.text)
			cp.Fields["summary"] = c.summary
			res := fx.apply(t, PlanRow{Key: "3", Op: "new", Origin: c.origin, Copies: []PlanCopy{cp}})
			refused := len(res.Refused) == 1 && strings.Contains(res.Refused[0].Reason, "widens from a private hub")
			if refused != c.widens || (len(res.Written["team"]) == 1) == c.widens {
				t.Errorf("apply: %+v, want refused as widening %v", res, c.widens)
			}
		})
	}
}

// From the hub-routing live test: HUB.md lists title under require, the plan put it in fields as well, and apply
// refused the row.
func TestApplyTakesARequiredTitleRepeatedInFields(t *testing.T) {
	fx := newApplyFx(t)
	row := PlanRow{Key: "1", Op: "new", Picked: true, Copies: []PlanCopy{orbitCopy("Tombstones expire after 60 days", "Devices offline for two months still learn about deletions.")}}
	row.Copies[0].Fields["title"] = "Tombstones expire after 30 days"
	if res := fx.apply(t, row); len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "fields.title differs") || len(res.Written) != 0 {
		t.Fatalf("two different titles are refused: %+v", res)
	}
	row.Copies[0].Fields["title"] = "Tombstones expire after 60 days"
	if res := fx.apply(t, row); len(res.Refused) != 0 {
		t.Fatalf("%+v", res)
	}
	b, err := os.ReadFile(filepath.Join(fx.orbitDir, "decisions", "2026-10-20-tombstones-expire-after-60-days.md"))
	if err != nil || strings.Count(string(b), "title:") != 1 || !strings.Contains(string(b), "title: Tombstones expire after 60 days\n") {
		t.Fatalf("the note holds its title once: %v\n%s", err, b)
	}
}

// ADR 0001, what stays: no silent skips. With the unattended run gone a row has two outcomes, written or refused
// with its reason, and every row of the plan is in one of them.
func TestApplyAnswersForEveryRow(t *testing.T) {
	fx := newApplyFx(t)
	res := fx.apply(t,
		PlanRow{Key: "1", Op: "new", Copies: []PlanCopy{orbitCopy("A", "a")}},
		PlanRow{Key: "2", Op: "new", Picked: true, Copies: []PlanCopy{teamCopy("B", "b")}},
		PlanRow{Key: "4", Op: "new", Copies: []PlanCopy{teamCopy("Weekend runs", personalNoteText)}},
		PlanRow{Key: "5", Op: "new", Copies: []PlanCopy{teamCopy("Plain lesson", "Use make test before commits.")}},
	)
	if len(res.Refused) != 2 || res.Refused[0].Key != "1" || !strings.Contains(res.Refused[0].Reason, "every-change") ||
		res.Refused[1].Key != "4" || !strings.Contains(res.Refused[1].Reason, "private") {
		t.Fatalf("rows 1 and 4 are refused, each with its reason: %+v", res.Refused)
	}
	var written []string
	man, _ := os.ReadFile(filepath.Join(fx.env.PendingDir, "team.manifest"))
	for _, line := range strings.Split(strings.TrimSpace(string(man)), "\n") {
		if f := strings.Split(line, "\t"); len(f) == 3 {
			written = append(written, f[1])
		}
	}
	if strings.Join(written, ",") != "2,5" || len(res.Written["team"]) != 2 || len(res.Written["orbit"]) != 0 {
		t.Fatalf("rows 2 and 5 are written to the team hub: manifest rows %v, %+v", written, res.Written)
	}
}

func TestApplyIsAllOrNothingPerRow(t *testing.T) {
	fx := newApplyFx(t)
	bad := orbitCopy("Half written", "x")
	bad.Kind = "nope"
	res := fx.apply(t, PlanRow{Key: "1", Op: "new", Picked: true, Copies: []PlanCopy{teamCopy("Half written", "x"), bad}})
	ents, _ := os.ReadDir(filepath.Join(fx.teamDir, "entries"))
	if len(res.Refused) != 1 || len(ents) != 0 {
		t.Fatalf("one failing copy writes none of the row: %+v, %d team files", res, len(ents))
	}
}

func TestApplyRefusesDirtyTargetAndManagedClone(t *testing.T) {
	fx := newApplyFx(t)
	writeFile(t, filepath.Join(fx.orbitDir, "timeline.md"), "# Timeline\nmy own unsaved edit\n")
	res := fx.apply(t, PlanRow{Key: "1", Op: "new", Picked: true, Copies: []PlanCopy{orbitCopy("A decision", "a")}})
	if len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "uncommitted") {
		t.Fatalf("%+v", res)
	}
	kb := teamCopy("K", "k")
	kb.Hub = "kb"
	res = fx.apply(t, PlanRow{Key: "2", Op: "new", Copies: []PlanCopy{kb}})
	if len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "ctx-promote start kb") {
		t.Fatalf("%+v", res)
	}
}

func TestApplyRefusesDuplicateHubInRow(t *testing.T) {
	fx := newApplyFx(t)
	res := fx.apply(t, PlanRow{Key: "1", Op: "new", Copies: []PlanCopy{teamCopy("A", "a"), teamCopy("B", "b")}})
	if len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "twice") {
		t.Fatalf("%+v", res)
	}
}

func TestApplyFailsClosedOnScannerError(t *testing.T) {
	fx := newApplyFx(t)
	newSecretScanner = func() (secretScanner, error) { return failingScanner{}, nil }
	resetSecretScanner()
	res := fx.apply(t,
		PlanRow{Key: "1", Op: "new", Copies: []PlanCopy{teamCopy("A", "a")}},
		PlanRow{Key: "2", Op: "new", Copies: []PlanCopy{{Hub: "personal", Kind: "fact", Title: "B", Body: "b", Fields: map[string]any{"summary": "b"}}}})
	if len(res.Refused) != 1 || res.Refused[0].Key != "1" || len(res.Written["personal"]) != 1 || len(res.Warnings) != 1 {
		t.Fatalf("team refused, personal written with a warning: %+v", res)
	}
}

func TestApplyUpdateSupersedeDispute(t *testing.T) {
	fx := newApplyFx(t)
	first := fx.apply(t, PlanRow{Key: "1", Op: "new", Picked: true, Copies: []PlanCopy{orbitCopy("Retry budget", "Seven."), teamCopy("Retry budget", "Seven.")}})
	gitIn(t, fx.orbitDir, "add", ".") // what ctx-promote commit does; apply refuses files with uncommitted changes
	gitIn(t, fx.orbitDir, "commit", "-q", "-m", "first")
	fx.reindex(t)
	tfm, _ := readFM(t, filepath.Join(fx.teamDir, first.Written["team"][0]))
	id := str(tfm["id"])
	oldGen, _, _ := parseCopyStamp(str(tfm["copy"]))

	if res := fx.apply(t, PlanRow{Key: "2", Op: "update", Target: "team/" + id, Copies: []PlanCopy{teamCopy("Retry budget", "Eight.")}}); len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "orbit") {
		t.Fatalf("an update needs every editable copy: %+v", res)
	}
	res := fx.apply(t, PlanRow{Key: "3", Op: "update", Target: "team/" + id, Picked: true, Copies: []PlanCopy{orbitCopy("Retry budget", "Eight."), teamCopy("Retry budget", "Eight.")}})
	if len(res.Refused) != 0 {
		t.Fatalf("%+v", res)
	}
	tfm2, tbody := readFM(t, filepath.Join(fx.teamDir, first.Written["team"][0]))
	newGen, h, _ := parseCopyStamp(str(tfm2["copy"]))
	if str(tfm2["id"]) != id || newGen <= oldGen || h != bodyHash(tbody) || !strings.Contains(tbody, "Eight.") {
		t.Fatalf("update rewrites in place with a new generation: %v", tfm2)
	}
	fx.reindex(t)

	sup := fx.apply(t, PlanRow{Key: "4", Op: "supersede", Target: "team/" + id, Copies: []PlanCopy{teamCopy("Retry budget v2", "Nine.")}})
	if len(sup.Refused) != 0 || len(sup.Written["team"]) != 2 {
		t.Fatalf("%+v", sup)
	}
	ofm, _ := readFM(t, filepath.Join(fx.teamDir, first.Written["team"][0]))
	if ofm["status"] != "deprecated" {
		t.Fatalf("the superseded entry is deprecated: %v", ofm)
	}
	var newPath string
	for _, w := range sup.Written["team"] {
		if w != first.Written["team"][0] {
			newPath = w
		}
	}
	nfm, _ := readFM(t, filepath.Join(fx.teamDir, newPath))
	if l := stringList(nfm["supersedes"]); len(l) != 1 || l[0] != id {
		t.Fatalf("supersedes %v", nfm["supersedes"])
	}
	fx.reindex(t)

	dis := fx.apply(t, PlanRow{Key: "5", Op: "dispute", Target: "team/" + str(nfm["id"]), Copies: []PlanCopy{{Hub: "team", Body: "Ops says the cap is 120 s (incident 2026-10-19)."}}})
	if len(dis.Refused) != 0 {
		t.Fatalf("%+v", dis)
	}
	dfm, dbody := readFM(t, filepath.Join(fx.teamDir, newPath))
	if dfm["status"] != "disputed" || !strings.Contains(dbody, "## Dispute\n\n2026-10-20: Ops says the cap is 120 s") {
		t.Fatalf("%v\n%s", dfm, dbody)
	}
}

func TestApplyLockBlocksSecondSession(t *testing.T) {
	fx := newApplyFx(t)
	unlock, err := hubLock("team")
	if err != nil {
		t.Fatal(err)
	}
	defer unlock()
	old := hubLockWait
	hubLockWait = 200 * time.Millisecond
	defer func() { hubLockWait = old }()
	if _, err := placeApply(fx.db, fx.hubs, registryExtras{}, []PlanRow{{Key: "1", Op: "new", Copies: []PlanCopy{teamCopy("A", "a")}}}, fx.env); err == nil || !strings.Contains(err.Error(), "busy") {
		t.Fatalf("%v", err)
	}
}

func TestEditNoteKeepsOrderAndAppends(t *testing.T) {
	got, err := editNote("---\nid: X\ntitle: T\nstatus: active\nowners: [a]\n---\nBody.\n", map[string]any{"status": "disputed"}, "## Dispute\n\nwhy")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(got, "---\nid: X\ntitle: T\nstatus: disputed\n") || !strings.HasSuffix(got, "Body.\n\n## Dispute\n\nwhy\n") {
		t.Fatalf("%q", got)
	}
}
