package main

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"testing"
)

// TestMain lets a test run this test binary as the ctx program itself (CTX_HELPER_MAIN set), so the test goes
// through main()'s own wiring: the command switch, the environment and the exit status. It is decided here,
// before any test runs, because ctx starts itself detached (os.Executable) and that child inherits the
// variable: decided inside a test function, the child would run the whole suite first.
func TestMain(m *testing.M) {
	if os.Getenv("CTX_HELPER_MAIN") != "" {
		main()
		os.Exit(0)
	}
	os.Exit(m.Run())
}

// runCtx runs ctx as its own process in dir, with only the given home and extra variables in its environment.
func runCtx(t *testing.T, home, dir string, env []string, args ...string) (stdout string, exit int) {
	t.Helper()
	cmd := exec.Command(os.Args[0], args...)
	cmd.Dir = dir
	cmd.Env = append([]string{"CTX_HELPER_MAIN=1", "HOME=" + home, "PATH=" + os.Getenv("PATH"), "CLAUDE_CODE_SESSION_ID=adr-0001"}, env...)
	var out, errOut bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &errOut
	err := cmd.Run()
	if ee, ok := err.(*exec.ExitError); ok {
		return out.String(), ee.ExitCode()
	}
	if err != nil {
		t.Fatalf("ctx %v did not start: %v", args, err)
	}
	return out.String(), 0
}

// The three variables the removed session-close run set (ADR 0001, "What goes").
var oldUnattendedVariables = []string{"CTX_VISIBILITY=team", "CTX_NO_PERSONAL=1", "CTX_REVIEW=1"}

const privateNoteKey = "personal/01M4B9ABCDEFGHJKMNPQRSTVW1"

// ADR 0001 (drop the unattended session-close review), consequences: "nothing can turn team-only mode on. The removal plan includes a test that proves the
// switch is gone, not only that the code compiles." The real program gets every variable the removed run set
// and must still read private hubs, write outside the main team hub and take a yes to widening, as an
// interactive session does; and the command that opted in to the run must be gone.
func TestOldUnattendedVariablesTurnNothingOn(t *testing.T) {
	_, teamDir := gitOrigin(t, map[string]string{
		"kinds.yaml": "decision: {label: decision, review_days: 365, required: [sources]}\n",
		"entries/01J9ZK3Q7R8M2V5X1B4N6D8F0A.md": "---\nid: 01J9ZK3Q7R8M2V5X1B4N6D8F0A\nkind: gotcha\ntitle: Billing retries are not idempotent\n" +
			"summary: Retrying POST /charges can double-charge. Always pass Idempotency-Key.\nstatus: active\nowners: [team:payments]\n---\nPass the Idempotency-Key header on every POST /charges.\n",
	})
	_, orbitDir := gitOrigin(t, map[string]string{"HUB.md": orbitHubMD, "timeline.md": "# Timeline\n"})
	persDir := t.TempDir()
	writeFile(t, filepath.Join(persDir, "entries", "01M4B9ABCDEFGHJKMNPQRSTVW1.md"),
		"---\nid: 01M4B9ABCDEFGHJKMNPQRSTVW1\nkind: preference\ntitle: Weekend runs\n---\n"+personalNoteText+"\n")
	home := syncHome(t,
		&Hub{Name: "team", Path: teamDir, Format: "builtin:ctx-agent", Visibility: "team", Mode: "editable"},
		&Hub{Name: "orbit", Path: orbitDir, Format: "hub", Visibility: "team", Mode: "editable"},
		&Hub{Name: "personal", Path: persDir, Format: "builtin:ctx-personal", Mode: "editable"})
	if _, err := syncHubs(syncOpts{}); err != nil {
		t.Fatal(err)
	}
	cwd := t.TempDir()
	ctx := func(args ...string) (string, int) { return runCtx(t, home, cwd, oldUnattendedVariables, args...) }

	if out, code := ctx("search", "trails on Saturday mornings"); code != 0 || !strings.Contains(out, "["+privateNoteKey+"]") {
		t.Errorf("search leaves the private note out (exit %d):\n%s", code, out)
	}
	if out, code := ctx("get", privateNoteKey, "--full"); code != 0 || !strings.Contains(out, personalNoteText) {
		t.Errorf("get does not read the private note (exit %d):\n%s", code, out)
	}
	if out, code := ctx("list"); code != 0 || !strings.Contains(out, "Weekend runs") {
		t.Errorf("list leaves the private note out (exit %d):\n%s", code, out)
	}

	out, code := ctx("status", "--json")
	var st struct {
		DefaultHub string `json:"default_hub"`
		Hubs       []struct{ Name, Visibility string }
	}
	if err := json.Unmarshal([]byte(out), &st); err != nil || code != 0 {
		t.Fatalf("status --json (exit %d): %v\n%s", code, err, out)
	}
	visibility := map[string]string{}
	for _, h := range st.Hubs {
		visibility[h.Name] = h.Visibility
	}
	if visibility["personal"] != "private" || st.DefaultHub != "personal" {
		t.Errorf("status hides the private hub or the default hub: hubs %v, default_hub %q", visibility, st.DefaultHub)
	}

	session, code := ctx("place", "session")
	session = strings.TrimSpace(session)
	if code != 0 || session == "" {
		t.Fatalf("place session (exit %d): %q", code, session)
	}
	writeFile(t, filepath.Join(session, "items.json"),
		`[{"key": "5", "layer": "team", "title": "Weekend runs", "text": "`+personalNoteText+`", "origin": "conversation"}]`)
	out, code = ctx("place", "signals")
	var sig struct {
		DefaultHub string `json:"default_hub"`
		Items      []struct {
			Origin     string
			Candidates []struct{ Hub string }
		}
	}
	if err := json.Unmarshal([]byte(out), &sig); err != nil || code != 0 || len(sig.Items) != 1 {
		t.Fatalf("place signals (exit %d): %v\n%s", code, err, out)
	}
	var candidates []string
	for _, c := range sig.Items[0].Candidates {
		candidates = append(candidates, c.Hub)
	}
	sort.Strings(candidates)
	if strings.Join(candidates, ",") != "orbit,personal,team" || sig.Items[0].Origin != privateNoteKey || sig.DefaultHub != "personal" {
		t.Errorf("signals narrow to the main team hub or hide the private origin: candidates %v, origin %q, default_hub %q",
			candidates, sig.Items[0].Origin, sig.DefaultHub)
	}

	writeFile(t, filepath.Join(session, "plan.json"), `[
  {"key": "1", "op": "new", "copies": [{"hub": "orbit", "kind": "decision", "title": "Retry budget is 7 attempts", "body": "Full jitter, capped at 90 s.", "fields": {"status": "active"}}]},
  {"key": "5", "op": "new", "widen_ok": true, "copies": [{"hub": "team", "kind": "decision", "title": "Weekend runs", "body": "`+personalNoteText+`",
    "fields": {"summary": "No meetings on Saturday mornings.", "owners": ["team:payments"], "sources": ["https://example.com/handbook"]}}]}
]`)
	out, code = ctx("place", "apply")
	var res struct {
		Written  map[string][]string `json:"written"`
		Refused  []refusal           `json:"refused"`
		Warnings []string            `json:"warnings"`
	}
	dec := json.NewDecoder(strings.NewReader(out))
	dec.DisallowUnknownFields() // a third outcome beside written and refused, as the removed run's "skipped" was, fails here
	err := dec.Decode(&res)
	trailers, _ := os.ReadFile(filepath.Join(session, "team.trailers"))
	if err != nil || code != 0 || len(res.Refused) != 0 || len(res.Written["orbit"]) != 2 || len(res.Written["team"]) != 1 ||
		!strings.Contains(string(trailers), "Widened-From: private (confirmed)") {
		t.Errorf("apply follows the unattended rules (exit %d, %v): %s\ntrailers: %q", code, err, out, trailers)
	}

	_, on := ctx("config", "auto-promote", "on")
	_, get := ctx("config", "get", "auto-promote")
	if _, err := os.Stat(filepath.Join(home, ".config", "ctx", "config.json")); on != 2 || get != 2 || !os.IsNotExist(err) {
		t.Errorf("the opt-in command still exists: on exit %d, get exit %d, config.json: %v", on, get, err)
	}
}
