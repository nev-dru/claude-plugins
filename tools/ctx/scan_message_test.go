package main

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

// From the hub-routing live test: the user accepted a row whose title came from a private note, and the commit was
// then refused because its message repeated that title. The yes covers that title only: a private title nobody
// accepted still stops the commit, also when it stands beside the accepted one.
func TestACommitMessageMayRepeatOnlyAcceptedPrivateTitles(t *testing.T) {
	const (
		accepted    = "Orbit and team: sync clients must send an Idempotency-Key on retries"
		notAccepted = "Parking permits renew every March at reception"
	)
	fx := newApplyFx(t)
	addPersonalNote(t, fx, "01M4B9ABCDEFGHJKMNPQRSTVW3", "Hub routing plan",
		"Task 12, live test. "+accepted+". Reply with linked copies. Then check that search shows one card and that both hubs hold a pending commit.")
	addPersonalNote(t, fx, "01M4B9ABCDEFGHJKMNPQRSTVW4", notAccepted,
		"Bring the car registration and last year's sticker, and expect to wait about twenty minutes in the queue there.")
	if err := saveHubs([]*Hub{&fx.hubs[0], &fx.hubs[2]}); err != nil {
		t.Fatal(err)
	}
	if _, err := syncHubs(syncOpts{}); err != nil {
		t.Fatal(err)
	}
	res := fx.apply(t, PlanRow{Key: "3", Op: "new", WidenOK: true, Copies: []PlanCopy{
		teamCopy(accepted, "Every retry carries the header, so a push that arrives twice is applied once.")}})
	if len(res.Written["team"]) != 1 {
		t.Fatalf("the accepted row is written: %+v", res)
	}
	trailers, err := os.ReadFile(filepath.Join(fx.env.PendingDir, "team.trailers"))
	if err != nil {
		t.Fatal(err)
	}
	t.Chdir(fx.teamDir)
	var out bytes.Buffer
	scanOut = &out
	defer func() { scanOut = os.Stdout }()
	for _, c := range []struct {
		name, message string
		exit          int
	}{
		{"the accepted title", "promote: 1 notes — " + accepted, 0},
		{"the accepted title in other case and punctuation, twice", "promote: orbit and team — sync clients must send an idempotency key on retries\n\n- " + accepted, 0},
		{"a private title nobody accepted, beside the accepted one", "promote: 2 notes — " + accepted + "; " + notAccepted, 1},
		{"a private title nobody accepted, alone", "promote: 1 notes — " + notAccepted, 1},
	} {
		t.Run(c.name, func(t *testing.T) {
			out.Reset()
			message := filepath.Join(t.TempDir(), "team.message") // laid out as ctx-promote commit writes it
			writeFile(t, message, c.message+"\n\n"+string(trailers))
			args := append([]string{"--hub", "team", "--manifest", filepath.Join(fx.env.PendingDir, "team.manifest"), "--text", message}, res.Written["team"]...)
			if exit, err := scanCommand(args, ""); exit != c.exit || err != nil {
				t.Fatalf("exit %d, want %d: %v %s", exit, c.exit, err, out.String())
			}
		})
	}
}
