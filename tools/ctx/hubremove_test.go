package main

import (
	"os"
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

// Requirement: ctx hub remove also refuses between ctx-promote commit and ctx-promote publish, when no ref holds the
// note yet and only the session's checkout under ~/.config/ctx/promote has it. It names the commit and the command that
// publishes it. A checkout with nothing left to publish does not hold the hub. The plugin's tests/test_two_writers.sh
// runs the command.
func TestHubRemoveRefusesWhileACheckoutHoldsAnUnpublishedNote(t *testing.T) {
	const id = "20260309-101500-411"
	for name, c := range map[string]struct {
		before func(t *testing.T, clone, checkout, sha string)
		flags  []string
		want   func(checkout, sha string) string // what the refusal says; nil when the hub goes
	}{
		"not published yet": {want: func(checkout, sha string) string {
			return "1 commit that the hub does not have:\n  " + sha + " promote: Retry budget is 7 attempts\n" +
				"the session that wrote this has not pushed yet: finish there, or\npublish first: ctx-promote publish orbit '" + checkout + "' main\nor pass --force"
		}},
		"the hub was made read-only meanwhile": {
			before: func(t *testing.T, _, _, _ string) { hubDo(t, "set", "orbit", "mode=read-only") },
			want: func(checkout, _ string) string {
				return "\npublish first: ctx hub set orbit mode=editable && ctx-promote publish orbit '" + checkout + "' main\n"
			}},
		// Both refusals offer --force, so the person has to read about both notes before they take the offer.
		"another note is kept as pending": {
			before: func(t *testing.T, clone, _, _ string) {
				keepNote(t, clone, "refs/ctx/pending/orbit/20260309-091200-288", "Uploads resume")
			},
			want: func(checkout, sha string) string {
				return " promote: Uploads resume\npush first: ctx-promote push orbit\n  " + sha + " promote: Retry budget is 7 attempts\n"
			}},
		// One command publishes a whole checkout, so it stands once under the commits it publishes.
		"two commits in the checkout, and one in another": {
			before: func(t *testing.T, clone, checkout, _ string) {
				writeAndCommitAs(t, checkout, "Carol Reyes", "carol@example.com", "promote: Logs are gzipped", map[string]string{"notes/logs.md": "Old logs are gzipped.\n"})
				commitNote(t, clone, filepath.Join(filepath.Dir(checkout), "orbit-20260309-111500-512"), "Uploads resume")
			},
			want: func(checkout, sha string) string {
				second, _ := gitCmd(checkout, "rev-parse", "HEAD")
				return "3 commits that the hub does not have:\n  " + sha + " promote: Retry budget is 7 attempts\n  " + second[:7] + " promote: Logs are gzipped\n" +
					"the session that wrote this has not pushed yet: finish there, or\npublish first: ctx-promote publish orbit '" + checkout + "' main\n"
			}},
		"git cannot read the checkout's commit": {
			before: func(t *testing.T, clone, _, _ string) {
				writeFile(t, filepath.Join(clone, ".git", "worktrees", "orbit-"+id, "HEAD"), strings.Repeat("a", 40)+"\n")
			},
			want: func(_, _ string) string {
				return "cannot tell which commits wait in its checkouts under " + filepath.Join(localCtxDir(), "promote") + ": git says fatal: "
			}},
		// git then leaves the checkout out of its list and says nothing.
		"git's record of the checkout is damaged": {
			before: func(t *testing.T, clone, _, _ string) {
				writeFile(t, filepath.Join(clone, ".git", "worktrees", "orbit-"+id, "gitdir"), "")
			},
			want: func(_, _ string) string {
				return "cannot tell which commits wait in its checkouts under " + filepath.Join(localCtxDir(), "promote") + ": the hub's clone has no record of orbit-" + id + "\n"
			}},
		"--force":   {flags: []string{"--force"}},
		"published": {before: func(t *testing.T, _, checkout, _ string) { gitIn(t, checkout, "push", "-q", "origin", "HEAD:main") }},
		"in a request": {before: func(t *testing.T, clone, _, sha string) {
			gitIn(t, clone, "update-ref", "refs/ctx/request/orbit/"+id, sha)
		}},
		"nothing committed": {before: func(t *testing.T, _, checkout, _ string) {
			gitIn(t, checkout, "checkout", "-q", "--detach", "origin/main")
		}},
		"the checkout's folder is gone": {before: func(t *testing.T, _, checkout, _ string) {
			if err := os.RemoveAll(checkout); err != nil {
				t.Fatal(err)
			}
		}},
	} {
		t.Run(name, func(t *testing.T) {
			clone := orbitClone(t)
			checkout := filepath.Join(localCtxDir(), "promote", "orbit-"+id)
			sha := commitNote(t, clone, checkout, "Retry budget is 7 attempts")[:7]
			// git names the checkout by its real path, and a scratch folder on macOS is behind a symbolic link.
			checkout, err := filepath.EvalSymlinks(checkout)
			if err != nil {
				t.Fatal(err)
			}
			if c.before != nil {
				c.before(t, clone, checkout, sha)
			}
			err = hubCommand(append([]string{"remove", "orbit"}, c.flags...))
			hs, _ := loadHubs()
			if c.want == nil {
				if err != nil || dirExists(clone) || findHub(hs, "orbit") != nil {
					t.Fatalf("the hub is still here: %v", err)
				}
				return
			}
			if want := c.want(checkout, sha); err == nil || !strings.Contains(err.Error(), want) {
				t.Fatalf("the refusal reads\n%v\nand not\n%s", err, want)
			}
			if at, _ := gitCmd(clone, "cat-file", "-t", sha); at != "commit" || findHub(hs, "orbit") == nil {
				t.Fatalf("the refusal changed the hub: commit %s reads %q", sha, at)
			}
		})
	}
}

// hubWithAKeptNote adds the editable hub orbit and keeps one commit in its clone under ref.
func hubWithAKeptNote(t *testing.T, ref string) (clone, sha string) {
	t.Helper()
	clone = orbitClone(t)
	return clone, keepNote(t, clone, ref, "Retry budget is 7 attempts")
}

// orbitClone adds the editable hub orbit for a person whose home folder has a space in its name, and returns its clone.
func orbitClone(t *testing.T) string {
	t.Helper()
	url, _ := gitOrigin(t, map[string]string{"HUB.md": orbitHubMD, "timeline.md": "# Timeline\n"})
	t.Setenv("HOME", filepath.Join(t.TempDir(), "carol reyes"))
	hubDo(t, "add", url, "--name", "orbit", "--editable")
	return filepath.Join(hubsDir(), "orbit")
}

// commitNote commits a note in a new checkout of the clone, as bin/ctx-promote start and commit do.
func commitNote(t *testing.T, clone, checkout, title string) (sha string) {
	t.Helper()
	gitIn(t, clone, "worktree", "add", "-q", "--detach", checkout, "origin/main")
	writeAndCommitAs(t, checkout, "Carol Reyes", "carol@example.com", "promote: "+title, map[string]string{
		"decisions/2026-03-09-" + strings.ReplaceAll(strings.ToLower(title), " ", "-") + ".md": retryNote(title, "active", title+", then the device parks.\n")})
	sha, _ = gitCmd(checkout, "rev-parse", "HEAD")
	return sha
}

// keepNote commits a note and keeps it under ref alone, as bin/ctx-promote does when the host refuses a push.
func keepNote(t *testing.T, clone, ref, title string) (sha string) {
	t.Helper()
	checkout := filepath.Join(t.TempDir(), "orbit-20260309-101500-411")
	sha = commitNote(t, clone, checkout, title)
	gitIn(t, clone, "update-ref", ref, sha)
	gitIn(t, clone, "worktree", "remove", "--force", checkout)
	return sha
}
