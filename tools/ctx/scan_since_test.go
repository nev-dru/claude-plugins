package main

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// These tests come from the goal of ctx hub new: a hub's host runs ctx scan on every change, so a note pushed
// without ctx is still checked. The host's computer has no hub list and no index, and says where the change starts
// with the commit it had before.

// hostScan runs the host's check on dir in a home that holds nothing, and fails when the check leaves anything there.
func hostScan(t *testing.T, dir, since string) (exit int, out string) {
	t.Helper()
	home := t.TempDir()
	t.Setenv("HOME", home)
	var b bytes.Buffer
	scanOut = &b
	defer func() { scanOut = os.Stdout }()
	exit, err := scanCommand([]string{"--range", dir, "--since", since}, "")
	if err != nil {
		t.Fatalf("the check could not run: %v", err)
	}
	if left, _ := os.ReadDir(home); len(left) > 0 {
		t.Fatalf("the check wrote %v into the home folder", left)
	}
	return exit, b.String()
}

func headOf(t *testing.T, dir string) string {
	t.Helper()
	out, err := exec.Command("git", "-C", dir, "rev-parse", "HEAD").Output()
	if err != nil {
		t.Fatal(err)
	}
	return strings.TrimSpace(string(out))
}

const zeroCommit = "0000000000000000000000000000000000000000" // what a host sends for a branch it had not seen

func TestTheHostJudgesWhatAChangeAdds(t *testing.T) {
	_, work := gitOrigin(t, map[string]string{"HUB.md": "---\nhub: payments\nformat: 1\n---\n\n## What belongs here\n\nHow the card payments retry.\n"})
	first := headOf(t, work)
	pushFile(t, work, "notes/retry.md", "---\ntitle: Retry a card payment twice\n---\n\nThe bank answers 503 for about a minute after a deploy.\n")
	if exit, out := hostScan(t, work, first); exit != 0 || !strings.Contains(out, "checked the commits since "+first[:7]+"; nothing has to stay out") {
		t.Fatalf("a clean note passes: exit %d\n%s", exit, out)
	}

	clean := headOf(t, work)
	token := fakeGitHubToken(41)
	pushFile(t, work, "notes/deploy.md", "---\ntitle: Deploy the payments service\n---\n\nexport GITHUB_TOKEN="+token+"\n")
	leaked := headOf(t, work)
	pushFile(t, work, "notes/deploy.md", "---\ntitle: Deploy the payments service\n---\n\nThe token is in the vault.\n")
	for name, since := range map[string]string{
		"the commit before":               clean,
		"a new branch":                    zeroCommit,
		"a commit the host does not hold": "1234567890123456789012345678901234567890",
	} {
		exit, out := hostScan(t, work, since)
		if exit != 1 || !strings.Contains(out, "commit "+leaked[:7]+" notes/deploy.md") || !strings.Contains(out, "secret (github-pat)") {
			t.Errorf("since %s: a secret a later commit deleted is still found: exit %d\n%s", name, exit, out)
		}
		if strings.Contains(out, token) {
			t.Errorf("since %s: the check printed the secret", name)
		}
	}
	if exit, out := hostScan(t, work, leaked); exit != 0 {
		t.Errorf("a change is judged by its own commits, not by those before it: exit %d\n%s", exit, out)
	}
}

func TestTheHostHoldsAChangeToTheRulesOfATeamHub(t *testing.T) {
	_, work := gitOrigin(t, map[string]string{"block.yaml": "- (?i)project nightjar\n"})
	since := headOf(t, work)
	pushFile(t, work, "notes/setup.md", "The script is in /Users/sam/bin/setup.sh, and Project Nightjar uses it.\n")
	exit, out := hostScan(t, work, since)
	if exit != 1 || !strings.Contains(out, "path (local-path)") || !strings.Contains(out, "block (block-team-block-yaml)") {
		t.Fatalf("a home folder's path and a term of the hub's block.yaml are found: exit %d\n%s", exit, out)
	}
}

// A person clears a false finding with the line the check prints, in the commit's own message.
func TestTheHostTakesTheAllowTheCheckPrinted(t *testing.T) {
	_, work := gitOrigin(t, map[string]string{"a.md": "seed\n"})
	since := headOf(t, work)
	note := "Example only: GITHUB_TOKEN=" + fakeGitHubToken(42) + "\n"
	pushFile(t, work, "notes/example.md", note)
	_, out := hostScan(t, work, since)
	_, rest, ok := strings.Cut(out, "fingerprint ")
	if !ok {
		t.Fatalf("the check prints a fingerprint: %s", out)
	}
	fingerprint, _, _ := strings.Cut(rest, "\n")
	gitIn(t, work, "commit", "-q", "--amend", "-m", "add an example", "-m", "Scan-Allowed: "+fingerprint+" — an invented token")
	if exit, out := hostScan(t, work, since); exit != 0 {
		t.Fatalf("exit %d\n%s", exit, out)
	}
}

// What a person types while they resolve a conflict is in the merge commit alone.
func TestTheHostReadsWhatAMergeCommitAdds(t *testing.T) {
	_, work := gitOrigin(t, map[string]string{"notes/retry.md": "Retry once.\n"})
	since := headOf(t, work)
	gitIn(t, work, "switch", "-q", "-c", "other")
	writeFile(t, filepath.Join(work, "notes/retry.md"), "Retry twice.\n")
	gitIn(t, work, "commit", "-q", "-am", "twice")
	gitIn(t, work, "switch", "-q", "main")
	writeFile(t, filepath.Join(work, "notes/retry.md"), "Retry three times.\n")
	gitIn(t, work, "commit", "-q", "-am", "three times")
	merge := exec.Command("git", "-C", work, "merge", "-q", "other")
	merge.Env = append(os.Environ(), gitIdentity...)
	if err := merge.Run(); err == nil {
		t.Fatal("the two edits conflict")
	}
	writeFile(t, filepath.Join(work, "notes/retry.md"), "Retry twice with GITHUB_TOKEN="+fakeGitHubToken(43)+"\n")
	gitIn(t, work, "commit", "-q", "-am", "resolve")
	if exit, out := hostScan(t, work, since); exit != 1 || !strings.Contains(out, "commit "+headOf(t, work)[:7]+" notes/retry.md") {
		t.Fatalf("exit %d\n%s", exit, out)
	}
}

func TestTheHostsCheckRefusesWhatItCannotAnswer(t *testing.T) {
	_, work := gitOrigin(t, map[string]string{"a.md": "seed\n"})
	syncHome(t, &Hub{Name: "vault", Path: work, Mode: "editable", Format: "plain"})
	for name, args := range map[string][]string{
		"a hub beside --since": {"--hub", "vault", "--range", work, "--since", zeroCommit},
		"files beside --since": {"--range", work, "--since", zeroCommit, "a.md"},
		"no folder":            {"--since", zeroCommit},
		"not a repository":     {"--range", t.TempDir(), "--since", zeroCommit},
	} {
		if exit, err := scanCommand(args, ""); exit != 2 || err == nil {
			t.Errorf("%s: exit %d, %v; want 2 and why", name, exit, err)
		}
	}
}
