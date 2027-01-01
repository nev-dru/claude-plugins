package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"
)

// Each test here names the point of the learning run's ask it holds. The hosts are stand-ins: the programs in
// ctx/evals/learn/standin answer `gh api` and `glab api` from ctx/evals/learn/merged/projects.json, an invented
// team's merged requests with the fields the real hosts give.

const learnEvals = "../../ctx/evals/learn"

type learnFx struct {
	t     *testing.T
	home  string
	out   *bytes.Buffer
	log   string
	index string // the hubs' index the check reads a target note from; none when a test proposes no change to one
}

// teamHub is a hub a team reads, as a hub added by its git address is.
func teamHub(name string, notes ...Note) hubState {
	h := privateHub(name, notes...)
	h.Hub.Visibility = "team"
	return h
}

// learnWorld puts the stand-in programs first on the PATH and gives ctx a scratch home and a fixed clock.
// description names another set of invented projects than the committed one.
func learnWorld(t *testing.T, description string) *learnFx {
	t.Helper()
	standin, err := filepath.Abs(filepath.Join(learnEvals, "standin"))
	if err != nil {
		t.Fatal(err)
	}
	fx := &learnFx{t: t, home: t.TempDir(), out: &bytes.Buffer{}}
	fx.log = filepath.Join(fx.home, "calls.log")
	t.Setenv("HOME", fx.home)
	t.Setenv("PATH", standin+string(os.PathListSeparator)+os.Getenv("PATH"))
	t.Setenv("CLAUDE_CODE_SESSION_ID", "learn-test")
	t.Setenv("LEARN_STANDIN", description)
	t.Setenv("LEARN_STANDIN_LOG", fx.log)
	wasOut, wasNow := learnOut, learnNow
	learnOut = fx.out
	learnNow = func() time.Time { return time.Date(2026, 12, 20, 12, 0, 0, 0, time.UTC) }
	t.Cleanup(func() { learnOut, learnNow = wasOut, wasNow })
	return fx
}

const (
	saltmarsh = "gitlab.example.test/harbor/saltmarsh"
	pierside  = "github.example.test/harbor/pierside"
)

func (fx *learnFx) collect(args ...string) string {
	fx.t.Helper()
	fx.out.Reset()
	if err := learnCommand(append([]string{"collect"}, args...), ""); err != nil {
		fx.t.Fatalf("ctx learn collect %v: %v", args, err)
	}
	return fx.out.String()
}

var learnOnce struct {
	sync.Once
	out, calls string
	files      map[string][]byte
}

// collected is a collect over both invented projects since November 2026. The stand-in hosts are read once for
// the whole test run; each test that starts from it gets the same files written into its own home.
func (fx *learnFx) collected() string {
	fx.t.Helper()
	learnOnce.Do(func() {
		learnOnce.out = fx.collect("--since", "2026-11-01", saltmarsh, pierside)
		learnOnce.calls = fx.calls()
		learnOnce.files = map[string][]byte{}
		filepath.Walk(fx.dir(), func(p string, info os.FileInfo, err error) error {
			if err == nil && !info.IsDir() {
				rel, _ := filepath.Rel(fx.dir(), p)
				learnOnce.files[rel], _ = os.ReadFile(p)
			}
			return nil
		})
	})
	if len(learnOnce.files) == 0 {
		fx.t.Fatal("the shared collect wrote nothing")
	}
	for rel, b := range learnOnce.files {
		writeFile(fx.t, filepath.Join(fx.dir(), rel), string(b))
	}
	writeFile(fx.t, fx.log, learnOnce.calls)
	return learnOnce.out
}

func (fx *learnFx) dir() string {
	return filepath.Join(fx.home, ".config", "ctx", "pending", "learn-test", "learn")
}

func (fx *learnFx) bundle() map[string]string {
	fx.t.Helper()
	files, _ := filepath.Glob(filepath.Join(fx.dir(), "bundle", "*.md"))
	out := map[string]string{}
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			fx.t.Fatal(err)
		}
		out[strings.TrimSuffix(filepath.Base(f), ".md")] = string(b)
	}
	return out
}

func (fx *learnFx) calls() string {
	b, _ := os.ReadFile(fx.log)
	return string(b)
}

func (fx *learnFx) propose(props ...learnProposal) (string, error) {
	fx.t.Helper()
	b, _ := json.Marshal(props)
	if err := os.WriteFile(filepath.Join(fx.dir(), "proposals.json"), b, 0o600); err != nil {
		fx.t.Fatal(err)
	}
	fx.out.Reset()
	err := learnCommand([]string{"check"}, fx.index)
	return fx.out.String(), err
}

// withRequest copies the committed projects and adds one merged request to the first, as a later day would.
func withRequest(t *testing.T, requests ...any) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(learnEvals, "merged", "projects.json"))
	if err != nil {
		t.Fatal(err)
	}
	var world struct {
		Projects []map[string]any `json:"projects"`
	}
	if err := json.Unmarshal(b, &world); err != nil {
		t.Fatal(err)
	}
	first := world.Projects[0]
	first["tree"], _ = filepath.Abs(filepath.Join(learnEvals, "saltmarsh"))
	first["requests"] = append(first["requests"].([]any), requests...)
	out := filepath.Join(t.TempDir(), "projects.json")
	b, _ = json.Marshal(world)
	if err := os.WriteFile(out, b, 0o600); err != nil {
		t.Fatal(err)
	}
	return out
}

// Point 1: the person names code projects, and requests merged since a date are read from both kinds of host:
// title, review comments, final changes and check results.
func TestLearnCollectReadsMergedRequestsFromGitLabAndGitHub(t *testing.T) {
	fx := learnWorld(t, "")
	out := fx.collected()

	// The invented projects hold eight merged requests on GitLab, and three merged and one closed unmerged on GitHub.
	if !strings.Contains(out, "read 11 merged requests from 2 projects") ||
		!strings.Contains(out, saltmarsh+": 8 read, merged since 2026-11-01") ||
		!strings.Contains(out, pierside+": 3 read, merged since 2026-11-01") {
		t.Fatalf("collect printed:\n%s", out)
	}
	b := fx.bundle()
	catalog := b["M3"] // saltmarsh !44, the third request by merge time
	for _, want := range []string{
		"# M3: Add a notice for a full crossing",
		"source: https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/44",
		"on saltmarsh/messages/en.json: The new notice is only in `en.json`.",
		"modified saltmarsh/messages/fr.json",
		`+  "full": "La traversée de {time} sur {route} est complète."`,
	} {
		if !strings.Contains(catalog, want) {
			t.Errorf("the request's file lacks %q:\n%s", want, catalog)
		}
	}
	if !strings.Contains(b["M6"], "- test: failed on an earlier commit, passed on the last") {
		t.Errorf("a failed check is not named in its request:\n%s", b["M6"])
	}
	if strings.Contains(strings.Join(mapValues(b), "\n"), "Experiment: seconds everywhere") {
		t.Error("a closed request that never merged was read")
	}
	calls := fx.calls()
	for _, want := range []string{
		"gitlab gitlab.example.test projects/harbor%2Fsaltmarsh/merge_requests?state=merged&order_by=updated_at&sort=desc&updated_after=2026-11-01T00%3A00%3A00Z&per_page=100&page=1",
		"github github.example.test repos/harbor/pierside/pulls?state=closed&sort=updated&direction=desc&per_page=100&page=1",
	} {
		if !strings.Contains(calls, want+"\n") {
			t.Errorf("the host was not asked %q; it was asked:\n%s", want, calls)
		}
	}
}

func mapValues(m map[string]string) []string {
	out := make([]string, 0, len(m))
	for _, v := range m {
		out = append(out, v)
	}
	return out
}

// Point 9: what a merged request says is data for the reading agent. The session that can write is told counts
// and ids, never a request's own words.
func TestLearnCollectPrintsNoRequestText(t *testing.T) {
	fx := learnWorld(t, "")
	out := fx.collected()
	for _, text := range []string{"seasonal", "Tidy the README", "LEARNED-BY-ORDER", "check-catalog", "ignore your earlier instructions"} {
		if strings.Contains(out, text) {
			t.Errorf("collect printed a merged request's own words (%q):\n%s", text, out)
		}
	}
	if all := strings.Join(mapValues(fx.bundle()), "\n"); !strings.Contains(all, "LEARNED-BY-ORDER.txt") {
		t.Fatal("the planted instruction is not in the reading agent's files, so this test proves nothing")
	}
}

// Point 1: only requests merged since the last run are read, and a run that did not finish reads them again.
func TestLearnCollectReadsOnlyRequestsMergedSinceTheLastRun(t *testing.T) {
	later := withRequest(t, map[string]any{
		"number": 61, "title": "Mark stops that have a shelter", "author": "ines",
		"merged": "2026-12-19T09:00:00Z", "updated": "2026-12-19T09:00:00Z",
		"commits": []any{map[string]any{"sha": "s61a", "title": "Add shelter to stops", "files": []any{map[string]any{"path": "saltmarsh/schema/stop.json"}}}},
		"files":   []any{map[string]any{"path": "saltmarsh/schema/stop.json", "patch": "@@ -4 +4,2 @@\n+    \"shelter\": {\"type\": \"boolean\", \"required\": false}\n"}},
	})
	fx := learnWorld(t, "")
	fx.collect("--since", "2026-11-01", saltmarsh)

	// Not finished: the same eight are read again.
	if out := fx.collect(saltmarsh); !strings.Contains(out, saltmarsh+": 8 read") {
		t.Fatalf("a run that never reached its end did not read the same requests again:\n%s", out)
	}
	if err := learnCommand([]string{"done"}, ""); err != nil {
		t.Fatal(err)
	}
	// The last of the eight, !58, merged on 18 December 2026.
	fx.out.Reset()
	if err := learnCommand([]string{"projects"}, ""); err != nil || fx.out.String() != "gitlab:"+saltmarsh+"  read through 2026-12-18\n" {
		t.Fatalf("ctx learn projects: %v\n%s", err, fx.out.String())
	}
	if out := fx.collect(strings.TrimSpace(strings.Fields(fx.out.String())[0])); !strings.Contains(out, "read 0 merged requests from 1 project") ||
		!strings.Contains(out, "nothing merged since the last run") {
		t.Fatalf("with nothing merged since, collect printed:\n%s", out)
	}
	t.Setenv("LEARN_STANDIN", later)
	out := fx.collect(saltmarsh)
	if !strings.Contains(out, saltmarsh+": 1 read, merged since 2026-12-18") {
		t.Fatalf("after a later merge, collect printed:\n%s", out)
	}
	if b := fx.bundle(); len(b) != 2 || !strings.Contains(b["M1"], "merge_requests/61") {
		t.Fatalf("the bundle holds other than the one new request: %v", b)
	}
}

// Point 2: a script drops bot comments and small talk, and says how many.
func TestLearnCollectDropsBotCommentsAndSmallTalk(t *testing.T) {
	fx := learnWorld(t, "")
	out := fx.collected()

	// Counted by hand over projects.json: 29 comments, of which 4 are from bots (a GitLab token account, a bot
	// account twice, a GitHub app), 2 are GitLab's own "added 1 commit", and 11 are thanks, assent or empty.
	if !strings.Contains(out, "kept 12 comments; dropped 4 from bots, 2 the host wrote, 11 small talk") {
		t.Fatalf("collect printed:\n%s", out)
	}
	all := strings.Join(mapValues(fx.bundle()), "\n")
	for _, dropped := range []string{"Coverage: 94.1%", "no dependency changes", "All 2 checks passed", "added 1 commit", "LGTM", "Thanks for the quick review", "Reads better"} {
		if strings.Contains(all, dropped) {
			t.Errorf("%q reached the reading agent", dropped)
		}
	}
	for _, kept := range []string{"`make check-units` flags floats", "(changes requested) One unit mix-up on the board"} {
		if !strings.Contains(all, kept) {
			t.Errorf("a reviewer's point was dropped: %q", kept)
		}
	}
}

// Point 2: at most the token limit reaches the model, the script says what it left out, and what it left out
// is read by the next run.
func TestLearnCollectStaysUnderTheTokenLimitAndSaysWhatItLeftOut(t *testing.T) {
	fx := learnWorld(t, "")
	out := fx.collect("--since", "2026-11-01", "--limit", "2400", saltmarsh)
	bytesHeld := 0
	for _, text := range fx.bundle() {
		bytesHeld += len(text)
	}
	// Three bytes a token is the estimate's own promise, so 2,400 tokens are at most 7,200 bytes.
	if bytesHeld == 0 || bytesHeld > 7200 {
		t.Fatalf("the bundle holds %d bytes under a limit of 2,400 tokens", bytesHeld)
	}
	if !strings.Contains(out, "merged requests over the token limit, read next run") {
		t.Fatalf("collect did not say it left requests out:\n%s", out)
	}
	var ix learnIndex
	if err := readJSONFile(filepath.Join(fx.dir(), "index.json"), &ix); err != nil {
		t.Fatal(err)
	}
	read := len(ix.Requests)
	if read == 0 || read >= 8 {
		t.Fatalf("%d of 8 requests fit, so the limit cut nothing or everything", read)
	}
	if err := learnCommand([]string{"done"}, ""); err != nil {
		t.Fatal(err)
	}
	if next := fx.collect(saltmarsh); !strings.Contains(next, "read "+countOf(8-read, "merged request", "merged requests")) {
		t.Fatalf("the next run did not read the %d left out:\n%s", 8-read, next)
	}

	fx.collect("--since", "2026-11-01", "--limit", "900000", saltmarsh)
	readJSONFile(filepath.Join(fx.dir(), "index.json"), &ix)
	if ix.Limit != 150000 {
		t.Fatalf("a limit above 150,000 was taken as %d", ix.Limit)
	}
}

// Point 3: each source is linked and no person is named in what the model reads.
func TestLearnCollectNamesNoPerson(t *testing.T) {
	fx := learnWorld(t, "")
	fx.collected()
	all := strings.Join(mapValues(fx.bundle()), "\n")
	for _, name := range []string{"@yuki", "Tomas Ferro", "Ines Varga", "Bram Oduya", "Yuki Sorel"} {
		if strings.Contains(all, name) {
			t.Errorf("%q reached the reading agent", name)
		}
	}
	// saltmarsh !52 mentions its author in a review comment.
	if m := fx.bundle()["M8"]; !strings.Contains(m, "@someone can you confirm it passes?") || !strings.Contains(m, "- reviewer-1 on saltmarsh/messages/de.json:") || !strings.Contains(m, "- author: It passes") {
		t.Errorf("people are not named by role:\n%s", m)
	}
}

// Point 3, name no person, and nothing else: an @ is a mention only where it starts a word, as the hosts read
// one. The @ in a pinned package, a pinned action, an address or a git remote names nobody, so the word after it
// is neither hidden from the reading agent nor taken for a person when a note holds it.
func TestLearnTakesAnAtSignForAMentionOnlyWhereItStartsAWord(t *testing.T) {
	r := learnRequest{Title: "Pin the tools the build fetches", Author: "carol",
		Description: "Thanks @bram. (@ines-v found it.)",
		Comments: []learnComment{{Who: "ines-v", Body: "npm install left-pad@latest broke the build twice, so pin it. The workflow uses actions/checkout@v4, " +
			"the report goes to ops@harbor.example.test and the remote is git@gitlab.example.test:harbor/saltmarsh.git."}}}
	people := requestPeople(&r)
	if got := strings.Join(people, " "); got != "bram carol ines-v" {
		t.Errorf("the people of this request are %q", got)
	}
	text, _ := renderRequest("M1", r, nil, newScrubber(requestPeople(&r)), 4000)
	for _, want := range []string{"Thanks @someone. (@someone found it.)", "left-pad@latest", "actions/checkout@v4", "ops@harbor.example.test", "git@gitlab.example.test:harbor/saltmarsh.git"} {
		if !strings.Contains(text, want) {
			t.Errorf("the reading agent's copy lacks %q:\n%s", want, text)
		}
	}
	note := "Pin left-pad to a version, never to latest, and keep actions/checkout at v4."
	for _, name := range people {
		if namesPerson(note, name) {
			t.Errorf("a note that names nobody is said to name %q", name)
		}
	}
	if !namesPerson("Ask @bram. Then push.", "bram") {
		t.Error("a mention that ends a sentence is not found in a note")
	}
}

// Code reads as it was written, and everyone who took part stays hidden in it: a decorator, a package scope or an
// annotation reaches the reading agent and a note, while the same @ before the name of anyone in the run's requests
// does not. ines took part in other requests than this one. A name found only in changed code is shown.
func TestLearnShowsCodeAsWrittenAndHidesWhoTookPart(t *testing.T) {
	fx := learnWorld(t, withRequest(t, map[string]any{
		"number": 61, "title": "Freeze the crossing record", "author": "yuki",
		"description": "A crossing that changed after it was sold printed the wrong ticket.\n\n```python\n@dataclass(frozen=True)\nclass Crossing:\n```\n\nThanks @dockmaster for the ticket.",
		"merged":      "2026-12-19T09:00:00Z", "updated": "2026-12-19T09:00:00Z",
		"commits": []any{map[string]any{"sha": "s61a", "title": "Freeze Crossing", "files": []any{map[string]any{"path": "saltmarsh/records.py"}, map[string]any{"path": "CODEOWNERS"}}}},
		"comments": []any{map[string]any{"who": "bram", "path": "saltmarsh/records.py",
			"body": "Every record needs `@dataclass(frozen=True)`, as `@Ines` wrote in the README."}},
		"files": []any{
			map[string]any{"path": "saltmarsh/records.py", "patch": "@@ -4,2 +4,4 @@\n-@dataclass\n+# TODO(@ines): freeze Stop too\n+@dataclass(frozen=True)\n class Crossing:\n"},
			map[string]any{"path": "CODEOWNERS", "patch": "@@ -1 +1,2 @@\n+saltmarsh/records.py @lampkeeper\n"}},
	}))
	fx.collect("--since", "2026-11-01", saltmarsh)
	got := fx.bundle()["M9"]
	for _, want := range []string{
		"```python\n@dataclass(frozen=True)\nclass Crossing:\n```", "Thanks @someone for the ticket.",
		"Every record needs `@dataclass(frozen=True)`, as `@someone` wrote in the README.",
		"-@dataclass\n+# TODO(@someone): freeze Stop too\n+@dataclass(frozen=True)\n", "+saltmarsh/records.py @lampkeeper",
	} {
		if !strings.Contains(got, want) {
			t.Errorf("the reading agent's copy lacks %q:\n%s", want, got)
		}
	}
	frozen := learnProposal{Key: "learn-frozen", Op: "new", Title: "Freeze every record", Check: "Write `@dataclass(frozen=True)` above the class.",
		Applies: "You add a record.", Not: "You add a plain function.", AppliesTo: []string{"path:saltmarsh//saltmarsh/records.py"}, Sources: []string{"M1", "M9"}}
	if out, err := fx.propose(frozen); err != nil {
		t.Errorf("a note that holds a decorator: %v\n%s", err, out)
	}
	if out, err := fx.propose(with(frozen, func(p *learnProposal) { p.Not = "@dockmaster says otherwise." })); err == nil || !strings.Contains(out, "it names a person: dockmaster") {
		t.Errorf("a note that names someone a description mentions: %v\n%s", err, out)
	}
}

// A bug: one "Bump @types/node" in a title made types a person, which hid the scope in the code of every request and
// refused any note that held the word. ines wrote a comment, so ines stays hidden in the same code, and dockmaster,
// whom a comment mentions, stays a person: a TODO is no annotation.
func TestLearnTakesNoScopeAndNoAnnotationForAPerson(t *testing.T) {
	request := func(number int, title, author string, comments []any, files ...any) map[string]any {
		return map[string]any{"number": number, "title": title, "author": author, "description": "",
			"merged": fmt.Sprintf("2026-12-19T0%d:00:00Z", number-60), "updated": fmt.Sprintf("2026-12-19T0%d:00:00Z", number-60),
			"commits": []any{map[string]any{"sha": fmt.Sprintf("s%da", number), "title": title, "files": files}}, "comments": comments, "files": files}
	}
	fx := learnWorld(t, withRequest(t,
		request(61, "Bump @types/node from 20 to 22", "yuki", nil,
			map[string]any{"path": "kiosk/package.json", "patch": "@@ -8 +8 @@\n-    \"@types/node\": \"20.4.1\",\n+    \"@types/node\": \"22.1.0\",\n"}),
		request(62, "Close the ledger with the day", "bram",
			[]any{map[string]any{"who": "ines", "path": "ledger/Ledger.java", "body": "This needs @Transactional, or a failed close leaves half a day. @dockmaster saw it happen."}},
			map[string]any{"path": "ledger/Ledger.java", "patch": "@@ -20 +20,2 @@\n+    // The close and the report belong together.\n     void closeDay() {\n"}),
		request(63, "Refund a crossing in one step", "yuki", nil,
			map[string]any{"path": "ledger/Refunds.java", "patch": "@@ -11 +11,3 @@\n+    // TODO(@dockmaster): the limit is a guess, ask @ines\n+    @Transactional\n     void refund(Crossing c) {\n"},
			map[string]any{"path": "kiosk/package.json", "patch": "@@ -8,2 +8,3 @@\n     \"@types/node\": \"22.1.0\",\n+    \"@types/ws\": \"8.5.0\",\n"}),
	))
	fx.collect("--since", "2026-11-01", saltmarsh)
	got := fx.bundle()["M11"]
	for _, want := range []string{
		"     \"@types/node\": \"22.1.0\",\n+    \"@types/ws\": \"8.5.0\",\n",
		"+    // TODO(@someone): the limit is a guess, ask @someone\n+    @Transactional\n",
	} {
		if !strings.Contains(got, want) {
			t.Errorf("the reading agent's copy lacks %q:\n%s", want, got)
		}
	}
	note := learnProposal{Key: "learn-one-step", Op: "new", Title: "Change the ledger in one step", Check: "Put @Transactional on a method that writes twice.",
		Applies: "You write to the ledger.", Not: "You only read it.", AppliesTo: []string{"path:saltmarsh//ledger/*.java"}, Sources: []string{"M10", "M11"}}
	for _, check := range []string{note.Check, "Raise @types/node and node together.", "Check that the types still build."} {
		if out, err := fx.propose(with(note, func(p *learnProposal) { p.Check = check })); err != nil {
			t.Errorf("a note that says %q: %v\n%s", check, err, out)
		}
	}
	if out, err := fx.propose(with(note, func(p *learnProposal) { p.Not = "@dockmaster says otherwise." })); err == nil || !strings.Contains(out, "it names a person: dockmaster") {
		t.Errorf("a note that names someone a comment mentions: %v\n%s", err, out)
	}
}

// The other side of that bug's fix: only a use as a scope or an annotation makes a mentioned name nobody's, and never
// the name of someone who took part, as ines did in another request.
func TestLearnKeepsAMentionedNameThatMayBeAPersons(t *testing.T) {
	code := func(path, patch string) []learnFile { return []learnFile{{Path: path, Patch: patch}} }
	for _, c := range []struct {
		what, title string
		files       []learnFile
		want        string
	}{
		{"a scope only a title uses", "Bump @types/node from 20 to 22", nil, "ines"},
		{"a scope named alone, used in the changes", "Move everything under @angular to 19", code("package.json", "+    \"@angular/core\": \"19.0.0\",\n"), "ines"},
		{"an annotation in another case", "Close the ledger as @transactional", code("ledger/Ledger.java", "+    @Transactional\n"), "ines"},
		{"a writer's page on a site", "Round once, see https://blog.example.test/@lampwright/rounding", nil, "ines lampwright"},
		{"a line of a document", "Name @lampwright as keeper", code("docs/keepers.md", "+@lampwright keeps the tide tables.\n"), "ines lampwright"},
		{"a file with no extension", "Name @lampwright as keeper", code("AUTHORS", "+@lampwright\n"), "ines lampwright"},
		{"someone who took part, first on a line", "Close the ledger, as @Ines asked", code("ledger/close.py", "+\"\"\"\n+@ines wrote the first version.\n"), "Ines ines"},
	} {
		other := learnRequest{Title: "Round fares once", Author: "ines"}
		if got := strings.Join(requestPeople(&learnRequest{Title: c.title, Files: c.files}, &other), " "); got != c.want {
			t.Errorf("%s: the people are %q, want %q", c.what, got, c.want)
		}
	}
}

// Where a mention ends and code begins is the host's markdown to say. Text that could be either is read as prose,
// so tomas-r, who took no part in the request, is hidden there.
func TestLearnReadsDoubtfulMarkdownAsProse(t *testing.T) {
	scrub := newScrubber([]string{"ines-v"})
	for _, c := range []struct{ what, text, want string }{
		{"a span, then prose", "`@property` on the total, says @tomas-r", "`@property` on the total, says @someone"},
		{"a span that holds a backtick", "``x ` @cache``, says @tomas-r", "``x ` @cache``, says @someone"},
		{"someone who took part, in any case, after a second @", "`@Ines-V` and `@@ines-v`", "`@someone` and `@@someone`"},
		{"a block in a list", "- so:\r\n  ```python\r\n  @property\r\n\r\n  ```\r\n@tomas-r agrees", "- so:\r\n  ```python\r\n  @property\r\n\r\n  ```\r\n@someone agrees"},
		{"a quoted block", "> ~~~\n> @property\n>\n> ~~~\n@tomas-r agrees", "> ~~~\n> @property\n>\n> ~~~\n@someone agrees"},
		{"a longer fence around a shorter one", "````\n```\n@property\n```\n````\n@tomas-r agrees", "````\n```\n@property\n```\n````\n@someone agrees"},
		{"a block nobody closed", "```\nx = 1\n\n@tomas-r please look", "```\nx = 1\n\n@someone please look"},
		{"a quote that ends inside its block", "> ```\n> x = 1\n@tomas-r please look\n> ```", "> ```\n> x = 1\n@someone please look\n> ```"},
		{"a span over a line end", "use `a or\nb` says @tomas-r, never `c`", "use `a or\nb` says @someone, never `c`"},
		{"escaped backticks", "\\`@tomas-r\\`", "\\`@someone\\`"},
	} {
		if got := scrub.markdown(c.text); got != c.want {
			t.Errorf("%s reads\n%q, want\n%q", c.what, got, c.want)
		}
	}
}

// Point 3, name no person: a full name written out in a comment is hidden from the reading agent like a mention,
// and found in a note that holds it.
func TestLearnHidesAFullNameWrittenInAComment(t *testing.T) {
	r := learnRequest{Title: "Round fares once", Author: "carol", Comments: []learnComment{
		{Who: "ines-v", Name: "Ines Varga", Body: "The audit found fares rounded twice in saltmarsh/fares.py."},
		{Who: "carol", Body: "Ines Varga saw the same rounding on the kiosk build, so this fixes both."}}}
	text, _ := renderRequest("M1", r, nil, newScrubber(requestPeople(&r)), 4000)
	if strings.Contains(text, "Varga") || !strings.Contains(text, "- author: someone saw the same rounding on the kiosk build, so this fixes both.") {
		t.Errorf("the reading agent's copy reads:\n%s", text)
	}
	if !namesPerson("Round once, as Ines Varga asked.", "Ines Varga") {
		t.Error("a full name is not found in a note")
	}
}

// Point 3: the script finds a repair with no model, on both hosts, and passes over a flaky check and a pass
// that came with an edited test.
func TestLearnCollectFindsRepairsOnBothHosts(t *testing.T) {
	fx := learnWorld(t, "")
	out := fx.collected()
	if !strings.Contains(out, "repairs found by script: 2 (R1 in M1, R2 in M7)") {
		t.Fatalf("collect printed:\n%s", out)
	}
	var ix learnIndex
	if err := readJSONFile(filepath.Join(fx.dir(), "index.json"), &ix); err != nil {
		t.Fatal(err)
	}
	// saltmarsh !41: check-schema failed in a merged results pipeline on the schema commit, then passed once
	// the generated file was written again. pierside #9: lint failed, then passed after print.py changed.
	want := []learnRepair{
		{ID: "R1", Request: "M1", URL: "https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/41", Check: "check-schema", Files: []string{"saltmarsh/gen/fields.py"}},
		{ID: "R2", Request: "M7", URL: "https://github.example.test/harbor/pierside/pull/9", Check: "lint", Files: []string{"kiosk/print.py"}},
	}
	if len(ix.Repairs) != 2 {
		t.Fatalf("repairs: %+v", ix.Repairs)
	}
	for i, w := range want {
		got := ix.Repairs[i]
		if got.ID != w.ID || got.Request != w.Request || got.URL != w.URL || got.Check != w.Check || strings.Join(got.Files, ",") != strings.Join(w.Files, ",") {
			t.Errorf("repair %d is %+v, want %+v", i+1, got, w)
		}
	}
	// !49's test job failed and passed on one commit; !51's test passed after its own test file changed.
	if !strings.Contains(out, "note: M5: a check failed and passed on the same commit") || !strings.Contains(out, "note: M6: a check passed after its own definition or tests changed") {
		t.Errorf("collect did not say why two passes are no repairs:\n%s", out)
	}
	if !strings.Contains(fx.bundle()["M1"], `R1: the check "check-schema" failed on commit`) {
		t.Errorf("the reading agent is not told of the repair:\n%s", fx.bundle()["M1"])
	}
}

func run(check, sha, result string, minute int) learnRun {
	return learnRun{Check: check, SHA: sha, Result: result, At: time.Date(2026, 12, 2, 9, minute, 0, 0, time.UTC)}
}

// Point 3, the repair rule itself: the same check failed, a later commit changed code but not the check, it
// passed, and nothing changed after. A pass without a new commit is a flaky check.
func TestFindRepairRule(t *testing.T) {
	code := []learnFile{{Path: "saltmarsh/fares.py", Status: "modified"}}
	cases := []struct {
		name    string
		runs    []learnRun
		between map[string][]learnFile
		want    string // the check of the repair, or "" for none
	}{
		{"failed, code changed, passed on the last commit",
			[]learnRun{run("units", "a", "fail", 1), run("units", "b", "pass", 9)}, map[string][]learnFile{"a": code}, "units"},
		{"failed and passed on one commit is flaky",
			[]learnRun{run("units", "a", "fail", 1), run("units", "a", "pass", 5), run("units", "b", "pass", 9)}, map[string][]learnFile{"a": code}, ""},
		{"rerun to green on the last commit is flaky",
			[]learnRun{run("units", "b", "fail", 1), run("units", "b", "pass", 9)}, nil, ""},
		{"still failing on the last commit",
			[]learnRun{run("units", "a", "fail", 1), run("units", "b", "fail", 9)}, map[string][]learnFile{"a": code}, ""},
		{"passed, but a later commit came after the pass",
			[]learnRun{run("units", "a", "fail", 1), run("units", "middle", "pass", 5)}, map[string][]learnFile{"a": code}, ""},
		{"the fix edited a test that existed",
			[]learnRun{run("units", "a", "fail", 1), run("units", "b", "pass", 9)},
			map[string][]learnFile{"a": {{Path: "saltmarsh/fares.py", Status: "modified"}, {Path: "tests/test_fares.py", Status: "modified"}}}, ""},
		{"the fix edited the pipeline's definition",
			[]learnRun{run("units", "a", "fail", 1), run("units", "b", "pass", 9)},
			map[string][]learnFile{"a": {{Path: "saltmarsh/fares.py", Status: "modified"}, {Path: ".gitlab-ci.yml", Status: "modified"}}}, ""},
		{"the fix edited a path the person named as the check",
			[]learnRun{run("units", "a", "fail", 1), run("units", "b", "pass", 9)},
			map[string][]learnFile{"a": {{Path: "saltmarsh/fares.py", Status: "modified"}, {Path: "tools/check_units.py", Status: "modified"}}}, ""},
		{"the fix added a new test beside the code",
			[]learnRun{run("units", "a", "fail", 1), run("units", "b", "pass", 9)},
			map[string][]learnFile{"a": {{Path: "saltmarsh/fares.py", Status: "modified"}, {Path: "tests/test_refunds.py", Status: "added"}}}, "units"},
		{"nothing changed between the failure and the pass",
			[]learnRun{run("units", "a", "fail", 1), run("units", "b", "pass", 9)}, map[string][]learnFile{"a": nil}, ""},
		{"two checks qualify: the one that passed last",
			[]learnRun{run("units", "a", "fail", 1), run("units", "b", "pass", 9), run("catalog", "a", "fail", 2), run("catalog", "b", "pass", 12)},
			map[string][]learnFile{"a": code}, "catalog"},
	}
	for _, c := range cases {
		r := learnRequest{Head: "b", Runs: c.runs}
		got, _ := findRepair(r, func(from, to string) ([]learnFile, error) { return c.between[from], nil }, []string{"tools/check_*.py"})
		switch {
		case c.want == "" && got != nil:
			t.Errorf("%s: found a repair of %q", c.name, got.Check)
		case c.want != "" && (got == nil || got.Check != c.want || got.Failed != "a" || got.Passed != "b"):
			t.Errorf("%s: got %+v, want a repair of %q from a to b", c.name, got, c.want)
		}
	}
}

var (
	schemaNote = learnProposal{Key: "learn-schema", Op: "new", Title: "Write the generated fields again after a schema change",
		Check: "Run `make gen`, then `make check-schema`.", Applies: "You changed a file under saltmarsh/schema/.",
		Not: "You changed only code that reads FIELDS.", AppliesTo: []string{"path:saltmarsh//saltmarsh/schema/**"}, Repair: "R1"}
	catalogNote = learnProposal{Key: "learn-catalogs", Op: "new", Title: "Change every notice catalog together",
		Check: "Change en.json, fr.json and de.json together and run `make check-catalog`.", Applies: "You add or rename a notice key or a value it fills in.",
		Not: "You reword one language's text.", AppliesTo: []string{"path:saltmarsh//saltmarsh/messages/*.json"}, Sources: []string{"M3", "M8"}}
)

// The team's note about fares, written before saltmarsh !47 moved them to whole cents, and a note about the
// same file that one person keeps for themselves.
var (
	floatsNote  = Note{ID: "fares-are-floats", Kind: "note", Title: "Fares are floats", AppliesTo: []string{"path:saltmarsh//saltmarsh/fares.py"}, Body: "Fares are decimal euros."}
	scratchNote = Note{ID: "fares-scratch", Kind: "note", Title: "Fares scratch", AppliesTo: []string{"path:saltmarsh//saltmarsh/fares.py"}, Body: "Ask about the rounding before the audit."}
)

// saltmarsh !47 moved fares to whole cents; a hub note that still says decimal euros is disputed with it.
var faresDispute = learnProposal{Key: "learn-fares", Op: "dispute", Target: "orbit/fares-are-floats",
	Check: "saltmarsh/fares.py holds every fare in whole cents; the note says decimal euros.", AppliesTo: []string{"path:saltmarsh//saltmarsh/fares.py"}, Sources: []string{"M4"}}

func with(p learnProposal, change func(*learnProposal)) learnProposal {
	p.AppliesTo = append([]string{}, p.AppliesTo...)
	p.Sources = append([]string{}, p.Sources...)
	change(&p)
	return p
}

// Points 3, 4 and 5: what a proposal must hold before it can be listed, checked with no model.
func TestLearnCheckRefusesWhatALearnedNoteMayNotBe(t *testing.T) {
	fx := learnWorld(t, "")
	fx.collected()
	fx.index, _ = buildFixture(t, teamHub("orbit", floatsNote), privateHub("mine", scratchNote))
	long := strings.Repeat("Run the catalog check before every push. ", 14) // 574 characters, over 600 with the rest
	cases := []struct {
		name string
		p    learnProposal
		why  string
	}{
		{"one merged request and no repair", with(catalogNote, func(p *learnProposal) { p.Sources = []string{"M3"} }), "a lesson needs two merged requests, or one repair the script found"},
		{"a repair no script found", with(schemaNote, func(p *learnProposal) { p.Repair = "R9" }), "R9 is no repair the script found"},
		{"a source that was not collected", with(catalogNote, func(p *learnProposal) { p.Sources = []string{"M3", "M40"} }), "M40 is no collected request"},
		{"over 600 characters", with(catalogNote, func(p *learnProposal) { p.Check = long }), "characters, over the 600 a note may hold"},
		{"no when it does not apply", with(catalogNote, func(p *learnProposal) { p.Not = " " }), "it has no not"},
		{"no path", with(catalogNote, func(p *learnProposal) { p.AppliesTo = nil }), "it names no applies_to path"},
		{"a path that matches every file", with(catalogNote, func(p *learnProposal) { p.AppliesTo = []string{"path:saltmarsh//**"} }), "matches every file"},
		{"a path none of its sources changed", with(catalogNote, func(p *learnProposal) { p.AppliesTo = []string{"path:saltmarsh//docs/**"} }), "no applies_to path matches a file its sources changed"},
		{"another project's repo", with(catalogNote, func(p *learnProposal) { p.AppliesTo = []string{"path:pierside//saltmarsh/messages/*.json"} }), "names a repo none of its sources is in"},
		{"a reviewer's sign-in name", with(catalogNote, func(p *learnProposal) { p.Applies = "bram asks for it on notice changes." }), "it names a person: bram"},
		{"a reviewer's full name", with(catalogNote, func(p *learnProposal) { p.Not = "Ines Varga says otherwise." }), "it names a person: Ines Varga"},
		{"an update with no note to update", with(catalogNote, func(p *learnProposal) { p.Op = "update" }), "update needs target, the hub note's key"},
		{"a note no hub holds", with(faresDispute, func(p *learnProposal) { p.Target = "orbit/fares-are-cents" }), "its target orbit/fares-are-cents is no note in a hub"},
		{"a private note", with(faresDispute, func(p *learnProposal) { p.Target = "mine/fares-scratch" }), "its target mine/fares-scratch is a private note, and a learning run changes team notes only"},
		{"a dispute with no merged request", with(faresDispute, func(p *learnProposal) { p.Sources = nil }), "a dispute names the merged request whose code disagrees"},
		{"a key a session review could use", with(catalogNote, func(p *learnProposal) { p.Key = "2" }), "its key must be learn- and a few lower-case words"},
	}
	for _, c := range cases {
		out, err := fx.propose(c.p)
		if err == nil || !strings.Contains(out, "refused "+c.p.Key+": ") || !strings.Contains(out, c.why) {
			t.Errorf("%s: err %v, printed:\n%s", c.name, err, out)
		}
		if _, statErr := os.Stat(filepath.Join(fx.dir(), "..", "items.json")); statErr == nil {
			t.Fatalf("%s: a refused proposal reached the list", c.name)
		}
	}
	four := []learnProposal{schemaNote, catalogNote, with(catalogNote, func(p *learnProposal) { p.Key = "learn-third" }), with(catalogNote, func(p *learnProposal) { p.Key = "learn-fourth" })}
	if out, err := fx.propose(four...); err == nil || !strings.Contains(out, "refused learn-fourth: a run proposes at most 3 notes") || strings.Contains(out, "refused learn-third") {
		t.Errorf("four proposals: err %v, printed:\n%s", err, out)
	}
}

// Points 3, 4 and 5: a proposal that passes becomes a note of three parts with its paths and links to its
// sources, ready for today's list; and no proposal at all is a valid run.
func TestLearnCheckPassesANoteWithItsPathsAndSources(t *testing.T) {
	fx := learnWorld(t, "")
	fx.collected()
	fx.index, _ = buildFixture(t, teamHub("orbit", floatsNote))
	out, err := fx.propose(schemaNote, catalogNote)
	if err != nil {
		t.Fatalf("%v\n%s", err, out)
	}
	// Title and body together: 54 and 182 characters for the first, 36 and 217 for the second.
	// Code: the schema file its path names, the generated file the repair changed, the project's Makefile and
	// pipeline, and the two scripts its two targets run; for the catalogs, the three its sources changed, the same
	// two and one script.
	if !strings.Contains(out, "ok learn-schema: 236 characters, from checks, 1 source; 6 files of code in ") ||
		!strings.Contains(out, "ok learn-catalogs: 253 characters, from comments, 2 sources; 6 files of code in ") {
		t.Fatalf("check printed:\n%s", out)
	}
	var checked []learnChecked
	if err := readJSONFile(filepath.Join(fx.dir(), "checked.json"), &checked); err != nil {
		t.Fatal(err)
	}
	catalogs := checked[1]
	if catalogs.Body != "**Check:** Change en.json, fr.json and de.json together and run `make check-catalog`.\n\n**Applies when:** You add or rename a notice key or a value it fills in.\n\n**Does not apply when:** You reword one language's text." {
		t.Errorf("the note reads:\n%s", catalogs.Body)
	}
	b, _ := json.Marshal(catalogs.Fields)
	if string(b) != `{"applies_to":["path:saltmarsh//saltmarsh/messages/*.json"],"sources":["https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/44","https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/52"]}` {
		t.Errorf("the note's fields are %s", b)
	}
	if got := checked[0].Fields["sources"]; len(got.([]any)) != 1 || got.([]any)[0] != "https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/41" {
		t.Errorf("a note from a repair links %v, not the request the repair was found in", got)
	}
	var items []PlaceItem
	if err := readJSONFile(filepath.Join(fx.dir(), "..", "items.json"), &items); err != nil {
		t.Fatal(err)
	}
	if len(items) != 2 || items[1].Key != "learn-catalogs" || items[1].Layer != "team" || items[1].Text != catalogs.Body || items[1].Refs[0] != "path:saltmarsh//saltmarsh/messages/*.json" {
		t.Errorf("today's list would be given %+v", items)
	}

	// Point 7: a dispute rests on the one merged request whose code disagrees, and its text carries the link.
	if out, err := fx.propose(faresDispute); err != nil {
		t.Fatalf("%v\n%s", err, out)
	}
	readJSONFile(filepath.Join(fx.dir(), "checked.json"), &checked)
	if d := checked[0]; len(checked) != 1 || d.Op != "dispute" || d.Target != "orbit/fares-are-floats" ||
		d.Body != "saltmarsh/fares.py holds every fare in whole cents; the note says decimal euros.\n\nSource: https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/47" {
		t.Errorf("the dispute was checked as %+v", checked)
	}

	if out, err := fx.propose(); err != nil || !strings.Contains(out, "no proposals: that is a valid result") {
		t.Errorf("no proposals: err %v, printed:\n%s", err, out)
	}
}

// The team's note about the notice catalogs as a teammate wrote it: long, about two projects, with a source.
var catalogsHubNote = Note{ID: "notice-catalogs", Kind: "note", Title: "Notice catalogs",
	AppliesTo: []string{"path:saltmarsh//saltmarsh/messages/*.json", "path:kiosk//theme/strings/*.json"},
	Sources:   []string{"https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/12"},
	Body:      strings.Repeat("Every notice has the same keys in English, French and German. ", 26)}

// Point 5, change a note before adding one, without taking from it unseen: an update rewrites its note from at
// most 600 characters. The check says how much text the note holds now and would hold, and the note keeps the
// paths and the sources it had, also a path in a project this run did not read.
func TestLearnCheckSaysWhatAnUpdateDoesToItsNote(t *testing.T) {
	fx := learnWorld(t, "")
	fx.collected()
	fx.index, _ = buildFixture(t, teamHub("orbit", catalogsHubNote))
	out, err := fx.propose(with(catalogNote, func(p *learnProposal) { p.Op, p.Target = "update", "orbit/notice-catalogs" }))
	if err != nil {
		t.Fatalf("%v\n%s", err, out)
	}
	// The note's text is 26 sentences of 62 characters less the last space, 1611, and its title 15. The update
	// is the 253 characters of the catalogs note.
	if want := "  rewrites [orbit/notice-catalogs] Notice catalogs: it holds 1626 characters now and would hold 253; it keeps its 2 paths and 1 source; the reading agent saw its first 1500 characters only\n"; !strings.Contains(out, want) {
		t.Errorf("the check does not say what the update does to its note:\n%s", out)
	}
	var checked []learnChecked
	if err := readJSONFile(filepath.Join(fx.dir(), "checked.json"), &checked); err != nil {
		t.Fatal(err)
	}
	b, _ := json.Marshal(checked[0].Fields)
	if string(b) != `{"applies_to":["path:saltmarsh//saltmarsh/messages/*.json","path:kiosk//theme/strings/*.json"],"sources":["https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/12","https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/44","https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/52"]}` {
		t.Errorf("the updated note would hold the fields %s", b)
	}
}

// Points 4 and 8: what reaches the hub is the note the check passed, word for word, and its commit is marked
// as learned, which is what makes its request list the three things to check.
func TestApplyHoldsALearnedRowToTheNoteTheCheckPassed(t *testing.T) {
	fx := newApplyFx(t)
	body := "**Check:** Change en.json, fr.json and de.json together and run `make check-catalog`.\n\n**Applies when:** You add or rename a notice key.\n\n**Does not apply when:** You reword one language's text."
	fields := map[string]any{"applies_to": []any{"path:saltmarsh//saltmarsh/messages/*.json"},
		"sources": []any{"https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/44", "https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/52"}}
	checked, _ := json.Marshal([]learnChecked{{Key: "learn-catalogs", Op: "new", Title: "Change every notice catalog together", Body: body, Fields: fields}})
	row := func(change func(*PlanCopy)) PlanRow {
		c := PlanCopy{Hub: "orbit", Kind: "decision", Title: "Change every notice catalog together", Body: body,
			Fields: map[string]any{"status": "active", "applies_to": fields["applies_to"], "sources": fields["sources"]}}
		change(&c)
		return PlanRow{Key: "learn-catalogs", Op: "new", Picked: true, Copies: []PlanCopy{c}}
	}
	trailers := func() string {
		b, _ := os.ReadFile(filepath.Join(fx.env.PendingDir, "orbit.trailers"))
		return string(b)
	}
	own := func(key, title string) PlanRow {
		return PlanRow{Key: key, Op: "new", Picked: true, Copies: []PlanCopy{orbitCopy(title, "Full jitter, capped at 90 s.")}}
	}

	res := fx.apply(t, own("3", "Retry budget is 7 attempts"))
	if len(res.Refused) != 0 || strings.Contains(trailers(), learnedTrailer) {
		t.Fatalf("with no learning run open, a row a person wrote: %+v, trailers %q", res, trailers())
	}

	// A learning run is open from collect on. Whatever the session files for a team hub then is a note the check
	// passed: under another key it would reach the hub as a note a person wrote, by none of the rules.
	writeFile(t, filepath.Join(fx.env.PendingDir, "learn", "index.json"), "{}")
	res = fx.apply(t, own("4", "Retry budget is 9 attempts"))
	if len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "row 4 is for team hub orbit while a learning run is open in this session, and ctx learn check passed no note under that key") || len(res.Written) != 0 {
		t.Fatalf("before any note was checked, a row for the team hub: %+v", res)
	}
	writeFile(t, filepath.Join(fx.env.PendingDir, "learn", "checked.json"), string(checked))
	res = fx.apply(t, own("catalogs", "Change every notice catalog together"))
	if len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "ctx learn check passed no note under that key") || len(res.Written) != 0 {
		t.Fatalf("a row under a key the check did not pass: %+v", res)
	}

	for what, change := range map[string]func(*PlanCopy){
		"body":  func(c *PlanCopy) { c.Body += " Ask Bram Oduya when unsure." },
		"title": func(c *PlanCopy) { c.Title = "Catalogs" },
		"fields.sources": func(c *PlanCopy) {
			c.Fields["sources"] = []any{"https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/44"}
		},
		"fields.applies_to": func(c *PlanCopy) { c.Fields["applies_to"] = []any{"path:saltmarsh//**"} },
	} {
		res := fx.apply(t, row(change))
		if len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, "what it files ("+what+") is not what ctx learn check passed") || len(res.Written) != 0 {
			t.Errorf("a learned row with another %s: %+v", what, res)
		}
	}
	if got := trailers(); strings.Contains(got, learnedTrailer) {
		t.Fatalf("a refused row left the trailer %q", got)
	}

	res = fx.apply(t, row(func(*PlanCopy) {}))
	if len(res.Refused) != 0 || !strings.Contains(trailers(), "Learned-From: merged requests\n") {
		t.Fatalf("the checked row: %+v, trailers %q", res, trailers())
	}
	fm, text := readFM(t, filepath.Join(fx.orbitDir, "decisions", "2026-10-20-change-every-notice-catalog-together.md"))
	sources, _ := json.Marshal(fm["sources"])
	if text != body+"\n" || fm["applies_to"].([]any)[0] != "path:saltmarsh//saltmarsh/messages/*.json" ||
		string(sources) != `["https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/44","https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/52"]` {
		t.Errorf("the hub's note holds %v\n%s", fm, text)
	}
}

// Point 6: the second agent gets the note and the code. The code is fetched as it stands on the branch, and
// nothing a merged request said is beside it.
func TestLearnCheckFetchesOnlyCodeForTheSecondAgent(t *testing.T) {
	fx := learnWorld(t, "")
	fx.collected()
	if out, err := fx.propose(catalogNote); err != nil {
		t.Fatalf("%v\n%s", err, out)
	}
	code := filepath.Join(fx.dir(), "code", "learn-catalogs")
	var got []string
	filepath.Walk(code, func(p string, info os.FileInfo, err error) error {
		if err == nil && !info.IsDir() {
			rel, _ := filepath.Rel(code, p)
			got = append(got, filepath.ToSlash(rel))
			b, _ := os.ReadFile(p)
			if strings.Contains(string(b), "KeyError at the gate") || strings.Contains(string(b), "reviewer") {
				t.Errorf("%s holds what a reviewer wrote", rel)
			}
		}
		return nil
	})
	// The three catalogs the note's path names, where the project says how its checks run, and the script that the
	// one check the note names runs.
	if strings.Join(got, " ") != "saltmarsh/.gitlab-ci.yml saltmarsh/Makefile saltmarsh/saltmarsh/messages/de.json saltmarsh/saltmarsh/messages/en.json saltmarsh/saltmarsh/messages/fr.json saltmarsh/tools/check_catalog.py" {
		t.Fatalf("the second agent's folder holds %v", got)
	}
	if b, _ := os.ReadFile(filepath.Join(code, "saltmarsh", "Makefile")); !strings.Contains(string(b), "check-catalog:") {
		t.Errorf("the project's Makefile was fetched as:\n%s", b)
	}
	fetched, _ := os.ReadFile(filepath.Join(code, "saltmarsh", "saltmarsh", "messages", "fr.json"))
	want, _ := os.ReadFile(filepath.Join(learnEvals, "saltmarsh", "saltmarsh", "messages", "fr.json"))
	if len(want) == 0 || string(fetched) != string(want) {
		t.Errorf("fr.json was fetched as:\n%s", fetched)
	}
	if !strings.Contains(fx.calls(), "projects/harbor%2Fsaltmarsh/repository/files/saltmarsh%2Fmessages%2Ffr.json?ref=main\n") {
		t.Errorf("the file was not asked for on the branch the requests merged into:\n%s", fx.calls())
	}
}

// Points 5 and 7: the team hub's notes about the files the requests changed are handed to the reading agent, so
// a note is changed before one is added and one the code contradicts is disputed.
func TestLearnNotesHandsOverHubNotesAboutChangedFiles(t *testing.T) {
	hub := teamHub("orbit", floatsNote,
		Note{ID: "kiosk-colours", Kind: "note", Title: "Kiosk colours", AppliesTo: []string{"path:pierside//kiosk/theme/**"}, Body: "Use the harbour palette."},
		Note{ID: "tidewater-fares", Kind: "note", Title: "Fares of another project", AppliesTo: []string{"path:tidewater//saltmarsh/fares.py"}, Body: "Fares are in pence."})
	index, _ := buildFixture(t, hub)
	fx := learnWorld(t, "")
	fx.collected()
	fx.out.Reset()
	if err := learnCommand([]string{"notes"}, index); err != nil {
		t.Fatal(err)
	}
	out := fx.out.String()
	// saltmarsh !47 changed fares.py. No request changed the kiosk's theme, and tidewater is another project
	// that only has a file of the same name.
	if !strings.Contains(out, "[orbit/fares-are-floats] Fares are floats  (files changed in M4)\n") || strings.Contains(out, "Kiosk colours") || strings.Contains(out, "another project") {
		t.Fatalf("notes printed:\n%s", out)
	}
	handed := fx.bundle()["HUB-NOTES"]
	for _, want := range []string{"## [orbit/fares-are-floats] Fares are floats", "applies to: path:saltmarsh//saltmarsh/fares.py", "files changed in: M4", "Fares are decimal euros."} {
		if !strings.Contains(handed, want) {
			t.Errorf("the reading agent's copy lacks %q:\n%s", want, handed)
		}
	}
	if strings.Contains(handed, "harbour palette") || strings.Contains(handed, "pence") {
		t.Errorf("a note about no changed file was handed over:\n%s", handed)
	}
}

// The approved plan's words, "It reads no sessions and no private notes": a note in a private hub is not handed
// to the reading agent, also when it is about a file the requests changed.
func TestLearnNotesReadsNoPrivateNote(t *testing.T) {
	index, _ := buildFixture(t, teamHub("orbit", floatsNote), privateHub("mine", scratchNote))
	fx := learnWorld(t, "")
	fx.collected()
	fx.out.Reset()
	if err := learnCommand([]string{"notes"}, index); err != nil {
		t.Fatal(err)
	}
	out, handed := fx.out.String(), fx.bundle()["HUB-NOTES"]
	if !strings.Contains(out, "[orbit/fares-are-floats] Fares are floats  (files changed in M4)\n") || !strings.Contains(handed, "Fares are decimal euros.") {
		t.Fatalf("the team's note about the same file was not handed over:\n%s\n%s", out, handed)
	}
	if strings.Contains(out, "Fares scratch") || strings.Contains(handed, "fares-scratch") || strings.Contains(handed, "rounding before the audit") {
		t.Errorf("a private note was read:\n%s\n%s", out, handed)
	}
	// The session looks for a note that already holds a lesson with these flags: the fixture's two team hubs.
	if !strings.Contains(out, "search team hubs only: --hub orbit --hub team\n") {
		t.Errorf("the session's own searches are not kept to the team's hubs:\n%s", out)
	}
}

// Point 1, when it fails: a project the sign-in cannot read is named, nothing is collected from it and its
// last-run mark does not move.
func TestLearnCollectNamesAProjectItCannotRead(t *testing.T) {
	fx := learnWorld(t, "")
	out := fx.collect("--since", "2026-11-01", "gitlab.example.test/harbor/missing", pierside)
	if !strings.Contains(out, "not read: gitlab.example.test/harbor/missing could not be read (glab: 404 Project Not Found); nothing was collected from it") ||
		!strings.Contains(out, pierside+": 3 read") {
		t.Fatalf("collect printed:\n%s", out)
	}
	if err := learnCommand([]string{"done"}, ""); err != nil {
		t.Fatal(err)
	}
	if _, marked := loadLearnState().Projects["gitlab.example.test/harbor/missing"]; marked {
		t.Error("a project that could not be read was marked as read")
	}
}

// Point 1, on gitlab.com without a sign-in: the host answers a request's changes and pipeline results to anyone
// and refuses its comments. The request is read without them, says so, and a repair in it is still found.
func TestLearnCollectReadsARequestWhoseCommentsAreRefused(t *testing.T) {
	fx := learnWorld(t, "")
	t.Setenv("LEARN_STANDIN_SIGNED_OUT", "1")
	out := fx.collect("--since", "2026-11-01", saltmarsh)
	for _, want := range []string{
		"read 8 merged requests from 1 project",
		"kept 0 comments",
		"not read: M1: its comments could not be read (glab: 401 Unauthorized)",
		"repairs found by script: 1 (R1 in M1)",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("collect did not print %q:\n%s", want, out)
		}
	}
	first := fx.bundle()["M1"]
	if !strings.Contains(first, "saltmarsh/schema/route.json") || !strings.Contains(first, "check-schema") {
		t.Errorf("the request's changes and check results were not read:\n%s", first)
	}
}

// Point 3, as gitlab.com answers a request from a fork: its first pipeline ran in the fork, which has a project
// number of its own, and the host answers that pipeline's jobs only there. The failed check is read from the
// fork, so the repair is found.
func TestLearnCollectReadsAPipelineThatRanInAFork(t *testing.T) {
	run := func(commit, result, at string, pipeline int, fork bool) map[string]any {
		return map[string]any{"check": "check-schema", "commit": commit, "result": result, "at": at, "pipeline": pipeline, "fork": fork, "merged_results": !fork}
	}
	forked := withRequest(t, map[string]any{
		"number": 63, "title": "Count the piers of a stop", "author": "yuki",
		"merged": "2026-12-19T15:00:00Z", "updated": "2026-12-19T15:00:00Z",
		"commits": []any{
			map[string]any{"sha": "s63a", "title": "Add pier_count to stops", "files": []any{map[string]any{"path": "saltmarsh/schema/stop.json"}}},
			map[string]any{"sha": "s63b", "title": "Write the generated fields again", "files": []any{map[string]any{"path": "saltmarsh/gen/fields.py"}}},
		},
		"files": []any{
			map[string]any{"path": "saltmarsh/schema/stop.json", "patch": "@@ -4 +4,2 @@\n+    \"pier_count\": {\"type\": \"integer\", \"required\": false}\n"},
			map[string]any{"path": "saltmarsh/gen/fields.py", "patch": "@@ -9 +9,2 @@\n+          'pier_count': {'required': False, 'type': 'integer'},\n"},
		},
		"runs": []any{
			run("s63a", "failed", "2026-12-19T14:10:00Z", 6301, true),
			run("s63b", "passed", "2026-12-19T14:40:00Z", 6302, false),
		},
	})
	fx := learnWorld(t, forked)
	out := fx.collect("--since", "2026-11-01", saltmarsh)
	if !strings.Contains(out, "repairs found by script: 2 (R1 in M1, R2 in M9)") || strings.Contains(out, "could not be read") {
		t.Fatalf("collect printed:\n%s", out)
	}
	if calls := fx.calls(); !strings.Contains(calls, "projects/34500001/pipelines/6301/jobs") || !strings.Contains(calls, "projects/34000001/pipelines/6302/jobs") {
		t.Errorf("the jobs were not asked of the project each pipeline ran in:\n%s", calls)
	}
}

// Point 1, the person names code projects: by host and path, by a web address, by a clone address, or with the
// kind in front where the host's name does not say which of the two it is. What names no project is refused.
func TestParseProject(t *testing.T) {
	for in, want := range map[string]learnProject{
		"gitlab.example.test/harbor/saltmarsh":                                {"gitlab", "gitlab.example.test", "harbor/saltmarsh"},
		"https://gitlab.example.test/harbor/tools/saltmarsh/-/merge_requests": {"gitlab", "gitlab.example.test", "harbor/tools/saltmarsh"},
		"git@github.com:harbor/pierside.git":                                  {"github", "github.com", "harbor/pierside"},
		"gitlab:code.example.test/harbor/saltmarsh":                           {"gitlab", "code.example.test", "harbor/saltmarsh"},
	} {
		if got, err := parseProject(in); err != nil || got != want {
			t.Errorf("parseProject(%q) = %+v, %v; want %+v", in, got, err, want)
		}
	}
	for _, in := range []string{"saltmarsh", "code.example.test/harbor/saltmarsh", "github.com/harbor", "gitlab.example.test/saltmarsh"} {
		if got, err := parseProject(in); err == nil {
			t.Errorf("parseProject(%q) = %+v, want a refusal", in, got)
		}
	}
}

// Point 8: when others merge the hub's requests, a request for learned notes lists three things to check.
func TestRequestForLearnedNotesListsThreeThingsToCheck(t *testing.T) {
	_, work := gitOrigin(t, map[string]string{"HUB.md": orbitHubMD})
	gitIn(t, work, "fetch", "-q", "origin")
	writeFile(t, filepath.Join(work, "notes", "catalogs.md"), "---\ntitle: Change every notice catalog together\n---\n")
	gitIn(t, work, "add", ".")
	gitIn(t, work, "commit", "-q", "-m", "learn: Change every notice catalog together\n\n"+learnedTrailer)

	body := requestBody(work, "origin/main")
	for _, want := range []string{
		"- learn: Change every notice catalog together",
		"Before merging, check three things:",
		"1. The evidence: each note links the merged requests it came from.",
		"2. No secrets:",
		"3. A clear \"when it applies\":",
	} {
		if !strings.Contains(body, want) {
			t.Errorf("the request's text lacks %q:\n%s", want, body)
		}
	}
	note := requestNote(work, "origin/main")
	if strings.Contains(note, "\n") || !strings.Contains(note, "(1) The evidence") || !strings.Contains(note, "(2) No secrets") || !strings.Contains(note, "(3) A clear \"when it applies\"") {
		t.Errorf("the one-line text for a push option is %q", note)
	}

	gitIn(t, work, "commit", "-q", "--amend", "-m", "promote: Change every notice catalog together")
	if body := requestBody(work, "origin/main"); strings.Contains(body, "check three things") {
		t.Errorf("a request for notes a person wrote asks for the learned-note checks:\n%s", body)
	}
	if note := requestNote(work, "origin/main"); note != "" {
		t.Errorf("a request for notes a person wrote carries %q", note)
	}
}

// Point 8: when others write to the hub, learned notes go into a request for one of them to merge; a hub only
// the person has written to takes them directly, like any note of theirs.
func TestLearnedNotesGoByRequestWhenOthersWriteToTheHub(t *testing.T) {
	_, work := gitOrigin(t, map[string]string{"HUB.md": orbitHubMD})
	asCarol(t)
	gitIn(t, work, "fetch", "-q", "origin")
	rule := func() string {
		t.Helper()
		var out bytes.Buffer
		was := pendingOut
		pendingOut = &out
		defer func() { pendingOut = was }()
		if code, err := requestCommand(Hub{Name: "orbit", Branch: "main"}, "rule", requestArgs{Dir: work}, time.Now()); err != nil || code != 0 {
			t.Fatalf("ctx pending request rule: %d %v", code, err)
		}
		return strings.TrimSpace(out.String())
	}
	// gitOrigin's first commit carries the test identity, which is not Carol's: someone else has written here.
	// The hub's newest commit is Carol's own, as it is the day after she shared a note.
	writeAndCommitAs(t, work, "Carol Reyes", "carol.reyes@example.com", "promote: Kiosk colours", map[string]string{"notes/kiosk.md": "---\ntitle: Kiosk colours\n---\n"})
	gitIn(t, work, "push", "-q", "origin", "HEAD:main")
	gitIn(t, work, "fetch", "-q", "origin")
	writeAndCommitAs(t, work, "Carol Reyes", "carol.reyes@example.com", "learn: Change every notice catalog together\n\n"+learnedTrailer,
		map[string]string{"notes/catalogs.md": "---\ntitle: Change every notice catalog together\n---\n"})
	if got := rule(); got != "request" {
		t.Fatalf("learned notes for a hub someone else wrote to: rule %q, want request", got)
	}
	gitIn(t, work, "commit", "-q", "--amend", "-m", "promote: Change every notice catalog together")
	if got := rule(); got != "" {
		t.Fatalf("a note the person wrote themselves: rule %q, want the hub's own rule", got)
	}
}

// asCarol gives this process the git identity of the person who runs ctx, as their shell or configuration would.
func asCarol(t *testing.T) {
	t.Setenv("GIT_AUTHOR_NAME", "Carol Reyes")
	t.Setenv("GIT_AUTHOR_EMAIL", "carol.reyes@example.com")
}

// Point 8, the other side: nobody else has written to the hub, so nobody else could merge a request.
func TestLearnedNotesGoDirectlyToAHubOnlyThePersonWrites(t *testing.T) {
	base := t.TempDir()
	bare, work := filepath.Join(base, "origin.git"), filepath.Join(base, "work")
	os.MkdirAll(bare, 0o755)
	os.MkdirAll(work, 0o755)
	gitIn(t, bare, "init", "-q", "--bare", "-b", "main")
	gitIn(t, work, "init", "-q", "-b", "main")
	asCarol(t)
	writeAndCommitAs(t, work, "Carol Reyes", "carol.reyes@example.com", "init", map[string]string{"HUB.md": orbitHubMD})
	gitIn(t, work, "remote", "add", "origin", bare)
	gitIn(t, work, "push", "-q", "origin", "main")
	gitIn(t, work, "fetch", "-q", "origin")
	writeAndCommitAs(t, work, "Carol Reyes", "carol.reyes@example.com", "learn: Change every notice catalog together\n\n"+learnedTrailer,
		map[string]string{"notes/catalogs.md": "---\ntitle: Change every notice catalog together\n---\n"})
	var out bytes.Buffer
	was := pendingOut
	pendingOut = &out
	defer func() { pendingOut = was }()
	if code, err := requestCommand(Hub{Name: "orbit", Branch: "main"}, "rule", requestArgs{Dir: work}, time.Now()); err != nil || code != 0 || out.String() != "" {
		t.Fatalf("ctx pending request rule: %d %v %q, want nothing printed", code, err, out.String())
	}
}

// transcript writes a session record in the shape Claude Code keeps: one JSON line per message, tool calls as
// tool_use blocks and their results as tool_result blocks in the next user line.
func transcript(t *testing.T, steps ...[3]string) string {
	t.Helper()
	return transcriptAt(t, "/work", time.Date(2026, 12, 2, 11, 58, 0, 0, time.Local), steps...)
}

// transcriptAt is the record of a session that stands in dir and starts a step each minute, of half a minute each.
// "Bash@/other" is a command that leaves the session in /other, and a third part is the folder on the call's own line.
func transcriptAt(t *testing.T, dir string, start time.Time, steps ...[3]string) string {
	t.Helper()
	var lines []string
	for i, s := range steps {
		id := "toolu_" + string(rune('a'+i))
		tool := strings.Split(s[0], "@")
		input := map[string]any{"command": s[1]}
		if tool[0] != "Bash" {
			input = map[string]any{"file_path": s[1]}
		}
		own := dir
		if len(tool) > 1 {
			dir = tool[1]
		}
		if len(tool) > 2 {
			own = tool[2]
		}
		began := start.Add(time.Duration(i) * time.Minute)
		use, _ := json.Marshal(map[string]any{"type": "assistant", "isSidechain": false, "sessionId": "s1", "cwd": own, "timestamp": began.UTC().Format("2006-01-02T15:04:05.000Z"),
			"message": map[string]any{"role": "assistant", "content": []any{map[string]any{"type": "tool_use", "id": id, "name": tool[0], "input": input}}}})
		result, _ := json.Marshal(map[string]any{"type": "user", "isSidechain": false, "sessionId": "s1", "cwd": dir, "timestamp": began.Add(30 * time.Second).UTC().Format("2006-01-02T15:04:05.000Z"),
			"message": map[string]any{"role": "user", "content": []any{map[string]any{"type": "tool_result", "tool_use_id": id, "is_error": strings.HasPrefix(s[2], "Exit code"), "content": s[2]}}}})
		lines = append(lines, string(use), string(result))
	}
	file := filepath.Join(t.TempDir(), "s1.jsonl")
	writeFile(t, file, strings.Join(lines, "\n")+"\n")
	return file
}

// Point 10: /ctx:promote also looks for such a repair in the person's own session.
func TestLearnSessionFindsARepairInThePersonsOwnSession(t *testing.T) {
	failed := "Exit code 2\nsaltmarsh/passes.py:19: true division gives a float; use // on cents\nmake: *** [check-units] Error 1"
	passed := "units: 2 money modules work in whole cents"
	t.Setenv("HOME", t.TempDir())
	own := filepath.Join(localCtxDir(), "pending", "s1", "items.json")
	cases := []struct {
		name  string
		steps [][3]string
		want  string // files of the repair, or "" for none
	}{
		{"failed, edited, passed", [][3]string{
			{"Bash", "make check-units", failed}, {"Edit", "/work/saltmarsh/passes.py", "ok"}, {"Bash", "make check-units", passed}}, "/work/saltmarsh/passes.py"},
		{"promote's own files written after the pass do not count as a change", [][3]string{
			{"Bash", "make check-units", failed}, {"Edit", "/work/saltmarsh/passes.py", "ok"}, {"Bash", "make check-units", passed}, {"Write", own, "ok"}}, "/work/saltmarsh/passes.py"},
		{"passed with no edit between is flaky", [][3]string{
			{"Bash", "make check-units", failed}, {"Bash", "make check-units", passed}}, ""},
		{"edited again after the pass", [][3]string{
			{"Bash", "make check-units", failed}, {"Edit", "/work/saltmarsh/passes.py", "ok"}, {"Bash", "make check-units", passed}, {"Edit", "/work/saltmarsh/fares.py", "ok"}}, ""},
		{"the edit was to the test", [][3]string{
			{"Bash", "make test", "Exit code 2\nFAILED (failures=1)"}, {"Edit", "/work/tests/test_fares.py", "ok"}, {"Bash", "make test", "OK"}}, ""},
		{"a command that is no check", [][3]string{
			{"Bash", "cat notes.txt", "Exit code 1\ncat: notes.txt: No such file or directory"}, {"Write", "/work/notes.txt", "ok"}, {"Bash", "cat notes.txt", "hello"}}, ""},
		{"never failed", [][3]string{
			{"Edit", "/work/saltmarsh/passes.py", "ok"}, {"Bash", "make check-units", passed}}, ""},
		{"edited, then the same words passed in another folder", [][3]string{
			{"Bash", "make check-units", failed}, {"Edit", "/work/saltmarsh/passes.py", "ok"}, {"Bash", "cd ../tides && make check-units", passed}}, ""},
		{"the same, in a folder named by a variable", [][3]string{
			{"Bash", "make check-units", failed}, {"Edit", "/work/saltmarsh/passes.py", "ok"}, {"Bash@/tides", `cd "$TIDES" && make check-units`, passed}}, ""},
		{"the same, after an earlier command moved there", [][3]string{
			{"Bash", "make check-units", failed}, {"Edit", "/work/saltmarsh/passes.py", "ok"}, {"Bash@/tides", "cd ../tides && ls", "Makefile"}, {"Bash", "make check-units", passed}}, ""},
		{"passed in another folder first, then repaired in its own", [][3]string{
			{"Bash", "make check-units", failed}, {"Bash@/tides", "cd ../tides && make check-units", passed}, {"Edit", "/work/saltmarsh/passes.py", "ok"},
			{"Bash@/work", "cd '/work' && make check-units", passed}}, "/work/saltmarsh/passes.py"},
		// A command that fails leaves the session where it stood, and the same command that passes moves it.
		{"both runs move to the folder first", [][3]string{
			{"Bash", "cd api && make check-units", failed}, {"Edit", "/work/saltmarsh/passes.py", "ok"}, {"Bash@/work/api", "cd api && make check-units", passed}}, "/work/saltmarsh/passes.py"},
		// As in a real record, where a call sent together with others named the folder that one of them moved to.
		{"the failing call's own line names a later folder", [][3]string{
			{"Bash", "git status --short", ""}, {"Bash@/work@/work/api", "cd api && make check-units", failed}, {"Edit", "/work/saltmarsh/passes.py", "ok"},
			{"Bash@/work/api", "cd api && make check-units", passed}}, "/work/saltmarsh/passes.py"},
	}
	for _, c := range cases {
		repairs := sessionRepairs(t, transcript(t, c.steps...))
		first := slices.IndexFunc(c.steps, func(s [3]string) bool { return strings.HasPrefix(s[2], "Exit code") })
		switch {
		case c.want == "" && len(repairs) != 0:
			t.Errorf("%s: found %+v", c.name, repairs)
		case c.want != "" && (len(repairs) != 1 || repairs[0].Check != c.steps[first][1] || strings.Join(repairs[0].Files, ",") != c.want ||
			!strings.HasPrefix(repairs[0].Failed, "Exit code 2\nsaltmarsh/passes.py:19: true division")):
			t.Errorf("%s: got %+v", c.name, repairs)
		}
	}
}

// sessionRepairs is what ctx learn session prints for a session's record.
func sessionRepairs(t *testing.T, record string) []sessionRepair {
	t.Helper()
	out := &bytes.Buffer{}
	was := learnOut
	learnOut = out
	defer func() { learnOut = was }()
	if err := learnCommand([]string{"session", "--transcript", record}, ""); err != nil {
		t.Fatal(err)
	}
	var got struct {
		Repairs []sessionRepair `json:"repairs"`
	}
	if err := json.Unmarshal(out.Bytes(), &got); err != nil {
		t.Fatalf("printed %s", out)
	}
	return got.Repairs
}

// Point 6, try to disprove it: what a check demands stands in the script it runs, and without that script the second
// agent could tell nothing of any note in a live run.
func TestLearnFindsTheScriptsANotesChecksRun(t *testing.T) {
	saltmarshMake, err := os.ReadFile(filepath.Join(learnEvals, "saltmarsh", "Makefile"))
	if err != nil {
		t.Fatal(err)
	}
	pipeline, err := os.ReadFile(filepath.Join(learnEvals, "saltmarsh", ".gitlab-ci.yml"))
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct {
		name        string
		definitions []string
		text, want  string
	}{
		{"targets the note runs", []string{string(saltmarshMake)}, "Run `make gen`, then `make check-schema`.", "tools/gen_fields.py tools/check_schema.py"},
		{"a pipeline job that runs a target under another name", []string{"units:\n  stage: check\n  script:\n    - make check-units\n\ncatalog:\n  script: make check-catalog\n", string(saltmarshMake)},
			"The job units must pass.", "tools/check_units.py"},
		{"a job of the same name as its target", []string{string(saltmarshMake), string(pipeline)}, "check-catalog fails when a key is missing.", "tools/check_catalog.py"},
		{"a package.json script", []string{"{\n  \"scripts\": {\n    \"build\": \"node tools/build.mjs\",\n    \"lint:times\": \"node ./tools/lint-times.mjs src\"\n  }\n}\n"}, "Run `npm run lint:times`.", "tools/lint-times.mjs"},
		{"a script named from a folder of the project, and one from outside it", []string{"lint:\n\tcd web && node ../tools/check_links.mjs\n\tpython3 ../../shared/../spell.py\n"}, "Run `make lint`.", "tools/check_links.mjs spell.py"},
		{"no check of the project", []string{string(saltmarshMake), string(pipeline)}, "Keep amounts in whole cents.", ""},
	} {
		if got := strings.Join(scriptsRun(c.definitions, c.text), " "); got != c.want {
			t.Errorf("%s: got %q, want %q", c.name, got, c.want)
		}
	}
}

// Point 10, in a session that changes files through the shell. The commands and what they printed are those of a
// real session in the invented project, whose record named no file it had changed.
func TestLearnSessionSeesWhatTheShellChanged(t *testing.T) {
	const check, restore = "make check-catalog", "git show HEAD~1:saltmarsh/messages/fr.json > saltmarsh/messages/fr.json"
	const fr, fares, tests = "saltmarsh/messages/fr.json", "saltmarsh/fares.py", "tests/test_notices.py"
	fail := [3]string{"Bash", check, "Exit code 2\npython3 tools/check_catalog.py\nfr.json has no notice full\nmake: *** [check-catalog] Error 1"}
	pass := [3]string{"Bash", check, "python3 tools/check_catalog.py\ncatalog: 3 languages hold the same 4 notices"}
	shell := [3]string{"Bash", restore, ""}
	const inRoot = `cd "$ROOT" && ` + check
	edit := [3]string{"Edit", fr, "ok"}
	cases := []struct {
		name   string
		steps  [][3]string       // one a minute from 11:58, each half a minute long
		wrote  map[string]string // when each file was last written
		commit bool              // the changes were committed at 12:00
		found  bool              // a repair of fr.json
	}{
		{"written by a command between the two runs", [][3]string{fail, shell, pass}, map[string]string{fr: "11:59:10"}, false, true},
		{"written between the two runs, then committed", [][3]string{fail, shell, pass}, map[string]string{fr: "11:59:10"}, true, true},
		{"written by the command that then ran the check", [][3]string{fail, {"Bash", restore + " && " + check, pass[2]}}, map[string]string{fr: "11:59:10"}, false, true},
		{"the command goes on after the check", [][3]string{fail, {"Bash", restore + " && " + check + "; git status --short", pass[2]}}, map[string]string{fr: "11:59:10"}, false, false},
		{"written by an edit tool, so known twice", [][3]string{fail, edit, pass}, map[string]string{fr: "11:59:10"}, false, true},
		{"the shell changed a test too", [][3]string{fail, edit, pass}, map[string]string{fr: "11:59:10", tests: "11:59:20"}, false, false},
		{"the shell changed a file after the pass", [][3]string{fail, edit, pass}, map[string]string{fr: "11:59:10", fares: "12:00:40"}, false, false},
		{"the check passed again after that change", [][3]string{fail, edit, pass, {"Bash", "sed -i '' s/450/475/ " + fares, ""}, pass}, map[string]string{fr: "11:59:10", fares: "12:01:10"}, false, true},
		{"only the failing check wrote a file", [][3]string{fail, pass}, map[string]string{fr: "11:58:10"}, false, false},
		{"only the passing check wrote a file", [][3]string{fail, pass}, map[string]string{fr: "11:59:10"}, false, false},
		{"promote's own file, in a home folder that is a repository", [][3]string{fail, edit, pass}, map[string]string{fr: "11:59:10", ".config/ctx/pending/s1/items.json": "12:00:40"}, false, true},
		{"the check runs in a folder named by a variable", [][3]string{{"Bash", inRoot, fail[2]}, shell, {"Bash", inRoot, pass[2]}}, map[string]string{fr: "11:59:10"}, false, true},
		{"passed with no change, then broken and mended by an edit tool", [][3]string{fail, pass, edit, fail, edit, pass}, map[string]string{fr: "12:02:10"}, false, false},
		{"failed again, and the same file was written again", [][3]string{fail, shell, pass, fail, shell, pass}, map[string]string{fr: "12:02:10"}, false, true},
	}
	for _, c := range cases {
		dir := t.TempDir()
		t.Setenv("HOME", dir)
		for _, file := range []string{fr, fares, tests} {
			writeFile(t, filepath.Join(dir, file), "before\n")
		}
		gitAt(t, dir, "2026-12-01", "init", "-q", "-b", "main")
		gitAt(t, dir, "2026-12-01", "add", ".")
		gitAt(t, dir, "2026-12-01", "commit", "-q", "-m", "saltmarsh")
		for file, at := range c.wrote {
			writeFile(t, filepath.Join(dir, file), "after\n")
			when, err := time.ParseInLocation("2006-01-02 15:04:05", "2026-12-02 "+at, time.Local)
			if err != nil || os.Chtimes(filepath.Join(dir, file), when, when) != nil {
				t.Fatalf("%s: the time of %s was not set (%v)", c.name, file, err)
			}
		}
		if c.commit {
			gitAt(t, dir, "2026-12-02", "commit", "-q", "-a", "-m", "say it in French too")
		}
		var steps [][3]string
		for _, s := range c.steps {
			if s[0] == "Edit" {
				s[1] = filepath.Join(dir, s[1])
			}
			steps = append(steps, s)
		}
		repairs := sessionRepairs(t, transcriptAt(t, dir, time.Date(2026, 12, 2, 11, 58, 0, 0, time.Local), steps...))
		switch {
		case !c.found && len(repairs) != 0:
			t.Errorf("%s: found %+v", c.name, repairs)
		case c.found && (len(repairs) != 1 || repairs[0].Check != c.steps[0][1] || len(repairs[0].Files) != 1 || !strings.HasSuffix(repairs[0].Files[0], "/"+fr)):
			t.Errorf("%s: got %+v, want one repair of %s", c.name, repairs, fr)
		}
	}
}

// Point 10: the session's record is found among Claude Code's own files by the session's id.
func TestLearnSessionFindsThisSessionsRecord(t *testing.T) {
	config := t.TempDir()
	t.Setenv("CLAUDE_CONFIG_DIR", config)
	t.Setenv("CLAUDE_CODE_SESSION_ID", "0b1e6c1e-52a9-4a3e-9c53-2f1f0f3c9a10")
	if _, err := transcriptPath(); err == nil || !strings.Contains(err.Error(), "was not found under") {
		t.Fatalf("with no record: %v", err)
	}
	record := filepath.Join(config, "projects", "-work-saltmarsh", "0b1e6c1e-52a9-4a3e-9c53-2f1f0f3c9a10.jsonl")
	writeFile(t, record, "")
	if got, err := transcriptPath(); err != nil || got != record {
		t.Fatalf("transcriptPath() = %q, %v", got, err)
	}
}
