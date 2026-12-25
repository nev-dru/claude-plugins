package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"math/rand"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// fakeGitHubToken builds a token shaped like a GitHub PAT at run time, so no real-looking key is committed.
func fakeGitHubToken(seed int64) string {
	const abc = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
	r := rand.New(rand.NewSource(seed))
	b := make([]byte, 36)
	for i := range b {
		b[i] = abc[r.Intn(len(abc))]
	}
	return "gh" + "p_" + string(b)
}

func hitChecks(hits []Hit) string {
	var out []string
	for _, h := range hits {
		out = append(out, h.Check+":"+h.Rule)
	}
	return strings.Join(out, ",")
}

func TestAllowMarkersDoNotHideSecrets(t *testing.T) {
	tok := fakeGitHubToken(1)
	st := newScanTarget(Hub{Name: "personal", Visibility: "private"}, nil, nil)
	hits, err := st.scan("note.md", "intro\nGITHUB_TOKEN="+tok+" # gitleaks:allow betterleaks:allow\n")
	if err != nil {
		t.Fatal(err)
	}
	if len(hits) != 1 || hits[0].Check != "secret" || hits[0].Line != 2 || hits[0].Match != tok {
		t.Fatalf("a secret is blocked in every hub, allow markers or not: %+v", hits)
	}
	if strings.Contains(hits[0].Excerpt, tok) || !strings.HasPrefix(hits[0].Fingerprint, hits[0].Rule+":") || len(hits[0].Fingerprint) != len(hits[0].Rule)+13 {
		t.Fatalf("excerpt must be masked and the fingerprint rule:12hex: %+v", hits[0])
	}
}

func TestPathsBlockOnlyTeamTargets(t *testing.T) {
	team := newScanTarget(Hub{Name: "team", Visibility: "team"}, nil, nil)
	priv := newScanTarget(Hub{Name: "personal", Visibility: "private"}, nil, nil)
	text := "clone into /Users/alice/dev/x\nsee ~/.config/ctx/local/entries/01ABC.md\nlink https://ex.com/Users/bob/ ok\n"
	hits, _ := team.scan("a.md", text)
	if got := hitChecks(hits); got != "path:local-path,path:personal-path" && got != "path:personal-path,path:local-path" {
		t.Fatalf("team target: %s", got)
	}
	if hits, _ := priv.scan("a.md", text); len(hits) != 0 {
		t.Fatalf("paths are fine in a private hub: %+v", hits)
	}
}

func TestBlockListsApplyWhereSpecSays(t *testing.T) {
	syncHome(t)
	teamRoot, orbitRoot := t.TempDir(), t.TempDir()
	writeFile(t, filepath.Join(teamRoot, "block.yaml"), "- '(?i)customer-x'\n")
	writeFile(t, filepath.Join(orbitRoot, "HUB.md"), "---\nhub: orbit\nblock: ['(?i)project falcon']\n---\n")
	hubs := []Hub{
		{Name: "team", Format: "builtin:ctx-agent", Visibility: "team", Mode: "editable", Path: teamRoot},
		{Name: "orbit", Format: "hub", Visibility: "team", Mode: "editable", Path: orbitRoot},
		{Name: "personal", Format: "builtin:ctx-personal", Visibility: "private", Mode: "editable", Path: t.TempDir()},
	}
	user := []string{`(?i)\bacme\b`}
	scan := func(target int, text string) string {
		hits, err := newScanTarget(hubs[target], hubs, user).scan("x.md", text)
		if err != nil {
			t.Fatal(err)
		}
		return hitChecks(hits)
	}
	if got := scan(0, "Project Falcon ships"); got != "block:block-hub" {
		t.Errorf("orbit's term into team: %q", got)
	}
	if got := scan(1, "Project Falcon ships"); got != "" {
		t.Errorf("orbit's term inside orbit: %q", got)
	}
	if got := scan(0, "Customer-X asked"); got != "block:block-team-block-yaml" {
		t.Errorf("team list into team: %q", got)
	}
	if got := scan(1, "Customer-X asked"); got != "" {
		t.Errorf("team list applies to the main team hub only: %q", got)
	}
	if got := scan(1, "Acme renewal"); got != "block:block-hubs-yaml" {
		t.Errorf("user list into orbit: %q", got)
	}
	if got := scan(2, "Acme renewal, Project Falcon, Customer-X"); got != "" {
		t.Errorf("no block list applies to a private hub: %q", got)
	}
}

func TestInvalidBlockPatternFailsClosed(t *testing.T) {
	if _, err := newScanTarget(Hub{Name: "team", Visibility: "team"}, nil, []string{"("}).scan("x.md", "text"); err == nil {
		t.Fatal("a pattern that does not compile must refuse the scan")
	}
}

type failingScanner struct{}

func (failingScanner) Find(string) ([]secretFinding, error) {
	return nil, errors.New("rules failed to load")
}

func TestScannerErrorIsReturned(t *testing.T) {
	old := newSecretScanner
	newSecretScanner = func() (secretScanner, error) { return failingScanner{}, nil }
	resetSecretScanner()
	defer func() { newSecretScanner = old; resetSecretScanner() }()
	if _, err := newScanTarget(Hub{Name: "personal", Visibility: "private"}, nil, nil).scan("x.md", "text"); err == nil {
		t.Fatal("a scanner error must reach the caller (writes to team hubs then fail closed)")
	}
}

type recordingTransport struct{ calls int }

func (r *recordingTransport) RoundTrip(*http.Request) (*http.Response, error) {
	r.calls++
	return nil, errors.New("no network in tests")
}

func TestSecretScanMakesNoNetworkCalls(t *testing.T) {
	rt := &recordingTransport{}
	old := http.DefaultTransport
	http.DefaultTransport = rt
	defer func() { http.DefaultTransport = old }()
	resetSecretScanner()
	if _, err := newScanTarget(Hub{Name: "personal", Visibility: "private"}, nil, nil).scan("x.md", "k="+fakeGitHubToken(2)); err != nil {
		t.Fatal(err)
	}
	if rt.calls != 0 {
		t.Fatalf("the secret scanner made %d network calls", rt.calls)
	}
}

func TestFingerprintClearsOnlyItsMatch(t *testing.T) {
	a, b := fakeGitHubToken(3), fakeGitHubToken(4)
	st := newScanTarget(Hub{Name: "personal", Visibility: "private"}, nil, nil)
	first, _ := st.scan("x.md", "k="+a)
	hits, err := runScan(st, nil, []scanInput{{Where: "x.md", Text: "k=" + a + "\nj=" + b, Allowed: map[string]bool{first[0].Fingerprint: true}}})
	if err != nil {
		t.Fatal(err)
	}
	if len(hits) != 1 || hits[0].Match != b {
		t.Fatalf("an allow clears one match, not the rule: %+v", hits)
	}
}

func TestPrivateOrigin(t *testing.T) {
	note := "I run trails on Saturday mornings before nine and never schedule meetings then."
	idx, _ := buildFixture(t, privateHub("personal", Note{ID: "01M4B9ABCDEFGHJKMNPQRSTVW1", Kind: "preference", Title: "Weekend runs", Body: note}))
	db, err := OpenIndex(idx)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for _, c := range []struct {
		text string
		want bool
	}{
		{"Team rule: " + note, true}, // the copy is mostly the note
		{strings.Repeat("Unrelated release process words here. ", 20) + note, true}, // a long item embeds the whole note
		{"Saturday mornings before nine", true},                                     // a short item found verbatim
		{"Use busy_timeout on every SQLite connection to avoid lock errors.", false},
		{"before nine", false}, // under 4 words: too common to judge
	} {
		hub, key, ok := privateOrigin(db, c.text)
		if ok != c.want || (ok && (hub != "personal" || key != "personal/01M4B9ABCDEFGHJKMNPQRSTVW1")) {
			t.Errorf("%q: %v %s %s", c.text, ok, hub, key)
		}
	}
}

func TestRangeInputsReadCommitsAndTrailers(t *testing.T) {
	_, work := gitOrigin(t, map[string]string{"a.md": "seed\n"})
	tok := fakeGitHubToken(5)
	writeFile(t, filepath.Join(work, "b.md"), "intro\nkey="+tok+"\n")
	gitIn(t, work, "add", ".")
	gitIn(t, work, "commit", "-q", "-m", "add b", "-m", "Scan-Allowed: github-pat:0123456789ab — test fixture\nWidened-From: private (confirmed)")
	writeFile(t, filepath.Join(work, "c.md"), "uncommitted, so not pushed\n")
	ins, err := rangeInputs(work, "main")
	if err != nil {
		t.Fatal(err)
	}
	var sawMsg, sawB, sawC bool
	for _, in := range ins {
		switch {
		case strings.HasSuffix(in.Where, " message"):
			sawMsg = strings.Contains(in.Text, "add b") && in.Allowed["github-pat:0123456789ab"] && in.Confirmed
		case strings.HasSuffix(in.Where, " b.md"):
			sawB = strings.Contains(in.Text, tok) && !strings.Contains(in.Text, "seed") && in.Confirmed
		case strings.Contains(in.Where, "c.md"):
			sawC = true
		}
	}
	if !sawMsg || !sawB || sawC {
		t.Fatalf("msg %v b %v c %v: %+v", sawMsg, sawB, sawC, ins)
	}
}

func TestScanCommandExitCodes(t *testing.T) {
	_, work := gitOrigin(t, map[string]string{"a.md": "seed\n"})
	syncHome(t, &Hub{Name: "vault", Path: work, Mode: "editable", Format: "plain"})
	var out bytes.Buffer
	scanOut = &out
	defer func() { scanOut = os.Stdout }()
	if code, err := scanCommand([]string{"--hub", "vault", "--range", work}, ""); code != 0 || err != nil {
		t.Fatalf("clean range: %d %v %s", code, err, out.String())
	}
	tok := fakeGitHubToken(6)
	writeFile(t, filepath.Join(work, "b.md"), "key="+tok+"\n")
	gitIn(t, work, "add", ".")
	gitIn(t, work, "commit", "-q", "-m", "add b")
	out.Reset()
	code, err := scanCommand([]string{"--hub", "vault", "--range", work}, "")
	var res struct{ Hits []Hit }
	json.Unmarshal(out.Bytes(), &res)
	if code != 1 || err != nil || len(res.Hits) != 1 || res.Hits[0].Check != "secret" {
		t.Fatalf("%d %v %s", code, err, out.String())
	}
	if strings.Contains(out.String(), tok) {
		t.Fatal("the matched secret is never printed")
	}
	if code, err := scanCommand([]string{"--hub", "nope", "--range", work}, ""); code != 2 || err == nil {
		t.Fatalf("unknown hub: %d %v", code, err)
	}
}
