package main

import (
	"path/filepath"
	"strings"
	"testing"
)

// Requirement: ctx hub remove deletes a clone ctx manages, so it refuses while that clone keeps a confirmed note that
// has not reached the hub, and names the note's commit with the command that pushes it. --force removes it anyway.
func TestHubRemoveRefusesWhileANoteWaitsInItsClone(t *testing.T) {
	const kept = "refs/ctx/pending/orbit/20260309-101500-411"
	const subject = " promote: Retry budget is 7 attempts\n"
	for name, c := range map[string]struct {
		before func(t *testing.T, clone string)
		flags  []string
		want   string // follows the commit's short id in the refusal; "" when the hub goes
	}{
		"the note waits": {want: subject + "push first: ctx-promote push orbit\n"},
		"the hub was made read-only while the note waits": {
			before: func(t *testing.T, _ string) { hubDo(t, "set", "orbit", "mode=read-only") },
			want:   subject + "push first: ctx hub set orbit mode=editable && ctx-promote push orbit\n"},
		"the clone has uncommitted files too": {
			before: func(t *testing.T, clone string) { writeFile(t, filepath.Join(clone, "timeline.md"), "# Lines\n") },
			want:   subject},
		"--force": {flags: []string{"--force"}},
		// What the named command leaves on a hub that takes no direct push: the host has the commit from then on.
		"the note is in a request": {before: func(t *testing.T, clone string) {
			gitIn(t, clone, "update-ref", "refs/ctx/request/orbit/20260309-101500-411", kept)
			gitIn(t, clone, "update-ref", "-d", kept)
		}},
	} {
		t.Run(name, func(t *testing.T) {
			clone, sha := hubWithAKeptNote(t, kept)
			if c.before != nil {
				c.before(t, clone)
			}
			err := hubCommand(append([]string{"remove", "orbit"}, c.flags...))
			hs, _ := loadHubs()
			if c.want == "" {
				if err != nil || dirExists(clone) || findHub(hs, "orbit") != nil {
					t.Fatalf("the hub is still here: %v", err)
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), "\n  "+sha[:7]+c.want) {
				t.Fatalf("the refusal does not name %s and what pushes it: %v", sha[:7], err)
			}
			if at, _ := gitCmd(clone, "rev-parse", kept); at != sha || findHub(hs, "orbit") == nil {
				t.Fatalf("the refusal changed the hub: %s ends in %q, not %s", kept, at, sha)
			}
		})
	}
}

// Requirement: a clone whose waiting notes ctx cannot list is kept as well. Its hub is set to a branch the host does not
// have, so git has nothing to compare the notes with.
func TestHubRemoveRefusesWhenItCannotTellWhatWaits(t *testing.T) {
	clone, _ := hubWithAKeptNote(t, "refs/ctx/pending/orbit/20260309-101500-411")
	hubDo(t, "set", "orbit", "branch=trunk")
	if err := hubCommand([]string{"remove", "orbit"}); err == nil || !strings.Contains(err.Error(), "origin/trunk") || !dirExists(clone) {
		t.Fatalf("a clone nobody could look into was not kept, or the refusal does not say why: %v", err)
	}
}

// hubWithAKeptNote adds the editable hub orbit and keeps one commit in its clone under ref, as bin/ctx-promote does when
// the host refuses a push.
func hubWithAKeptNote(t *testing.T, ref string) (clone, sha string) {
	t.Helper()
	url, _ := gitOrigin(t, map[string]string{"HUB.md": orbitHubMD, "timeline.md": "# Timeline\n"})
	syncHome(t)
	hubDo(t, "add", url, "--name", "orbit", "--editable")
	clone, work := filepath.Join(hubsDir(), "orbit"), filepath.Join(t.TempDir(), "orbit-20260309-101500-411")
	gitIn(t, clone, "worktree", "add", "-q", "--detach", work, "origin/main")
	writeAndCommitAs(t, work, "Carol Reyes", "carol@example.com", "promote: Retry budget is 7 attempts", map[string]string{
		"decisions/2026-03-09-retry-budget-is-7-attempts.md": retryNote("Retry budget is 7 attempts", "active", "Orbit sync retries a failed upload 7 times, then parks the device.\n")})
	sha, _ = gitCmd(work, "rev-parse", "HEAD")
	gitIn(t, clone, "update-ref", ref, sha)
	gitIn(t, clone, "worktree", "remove", "--force", work)
	return clone, sha
}
