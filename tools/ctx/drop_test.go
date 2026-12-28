package main

import (
	"strings"
	"testing"
)

// The tests here hold what a person reads before they take a commit back, and which commit has to go first. The
// plugin's tests/test_review_path.sh owns the journeys through bin/ctx-promote drop, on the host and off it.

// Requirement: a person sees the commit's text before they answer: a new note whole, a changed one as the lines that
// change, a removed one as the lines that go, and a character nobody can see by its number.
func TestCommitTextShowsWhatADropWouldLose(t *testing.T) {
	dir := writerRepo(t)
	writeAndCommitAs(t, dir, "Dana Cole", "dana@example.com", "seed notes", map[string]string{
		"notes/chunks.md": "---\ntitle: Chunks\n---\nUploads are split into 4 MB chunks.\n",
		"notes/queue.md":  "---\ntitle: Queue\n---\nThe queue is kept on disk.\n"})
	gitIn(t, dir, "rm", "-q", "notes/queue.md")
	writeAndCommitAs(t, dir, "Carol Reyes", "carol@example.com", "promote: 3 notes", map[string]string{
		"notes/chunks.md":  "---\ntitle: Chunks\n---\nUploads are split into 8 MB chunks.\n",
		"notes/Wi-Fi é.md": "---\ntitle: Wi-Fi\n---\nOn Wi-Fi\u200b the client uploads at once.\n"})
	sha, _ := gitCmd(dir, "rev-parse", "HEAD")
	lines, err := commitText(dir, sha)
	if err != nil {
		t.Fatal(err)
	}
	want := `
  notes/Wi-Fi é.md, a new file:
    ---
    title: Wi-Fi
    ---
    On Wi-Fi the client uploads at once.
    (left out here: zero-width U+200B)

  notes/chunks.md, changed lines:
    @@ -1,4 +1,4 @@
     ---
     title: Chunks
     ---
    -Uploads are split into 4 MB chunks.
    +Uploads are split into 8 MB chunks.

  notes/queue.md, removed:
    @@ -1,4 +0,0 @@
    ----
    -title: Queue
    ----
    -The queue is kept on disk.`
	if got := strings.Join(lines, "\n"); got != want {
		t.Fatalf("the text reads:\n%s\nwant:\n%s", got, want)
	}
}

// Requirement: a commit that a later waiting commit builds on is not dropped under it. Two notes that share only a
// line each in the hub's append file, and two edits made apart from each other, do not hold one another.
func TestALaterEditOfTheSameNoteHasToGoFirst(t *testing.T) {
	dir := writerRepo(t)
	gitIn(t, dir, "update-ref", "refs/remotes/origin/main", "HEAD")
	commit := func(subject string, files map[string]string) heldCommit {
		t.Helper()
		writeAndCommitAs(t, dir, "Carol Reyes", "carol@example.com", subject, files)
		sha, _ := gitCmd(dir, "rev-parse", "HEAD")
		return heldCommit{SHA: sha, Subject: subject}
	}
	h := Hub{Name: "orbit", Git: "https://gitlab.example.com/sync/orbit.git", Path: dir, Branch: "main"}
	const park = "decisions/2026-03-09-park.md"
	first := commit("promote: Park after 3 failures", map[string]string{park: "Park after 3.\n", "timeline.md": "# Timeline\n- Park after 3 failures\n"})
	other := commit("promote: Logs keep 30 days", map[string]string{"decisions/2026-03-09-logs.md": "30 days.\n", "timeline.md": "# Timeline\n- Park after 3 failures\n- Logs keep 30 days\n"})
	expect := func(when string, held []heldCommit, want string) {
		t.Helper()
		later, blocked, err := builtOnIt(h, held, first)
		if err != nil || blocked != (want != "") || later.Subject != want {
			t.Errorf("%s: held back by %q (%v, %v), want %q", when, later.Subject, blocked, err, want)
		}
	}
	expect("another decision after it", []heldCommit{first, other}, "")
	edit := commit("promote: Park after 5 failures", map[string]string{park: "Park after 5.\n"})
	expect("an edit of the same note after it", []heldCommit{first, other, edit}, edit.Subject)
	gitIn(t, dir, "checkout", "-q", "--detach", "origin/main")
	apart := commit("promote: Park after 7 failures", map[string]string{park: "Park after 7.\n"})
	expect("the same note written apart from it", []heldCommit{first, other, apart}, "")
	if _, err := heldByID(h, []heldCommit{first, other}, first.SHA[:6]); err == nil {
		t.Error("an id of 6 characters was taken")
	}
	if c, err := heldByID(h, []heldCommit{first, other}, other.SHA[:7]); err != nil || c.SHA != other.SHA {
		t.Errorf("the id ctx status prints names %v (%v)", c, err)
	}
}
