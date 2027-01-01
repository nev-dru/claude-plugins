package main

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
)

// The tests here hold the content-level facts of the change that let several people write to one hub. The
// plugin's tests/test_two_writers.sh owns the journeys through bin/ctx-promote: the retried push, the three
// answers, and the status wording for a moved branch, a refusal and an open question.

// Requirement: when only a hub's append file conflicts, ctx keeps the hub's lines and adds this writer's lines
// after them.
func TestMergeAppendKeepsTheHubsLinesThenAddsTheWriters(t *testing.T) {
	const base = "# Timeline\n- 2026-03-02 [[2026-03-02-retry-budget-is-7-attempts]] Retry budget is 7 attempts\n"
	const theirs = base + "- 2026-03-09 [[2026-03-09-uploads-are-chunked-at-4-mb]] Uploads are chunked at 4 MB\n"
	const mine = base + "- 2026-03-09 [[2026-03-09-park-after-3-auth-failures]] Park after 3 auth failures\n"
	for name, c := range map[string]struct {
		theirs, mine string
		renamed      map[string]string
		want         string
	}{
		"the writer's line follows the hub's": {theirs, mine, nil,
			theirs + "- 2026-03-09 [[2026-03-09-park-after-3-auth-failures]] Park after 3 auth failures\n"},
		"a line the hub already holds is not added twice": {
			theirs + "- 2026-03-09 [[2026-03-09-park-after-3-auth-failures]] Park after 3 auth failures\n", mine, nil,
			theirs + "- 2026-03-09 [[2026-03-09-park-after-3-auth-failures]] Park after 3 auth failures\n"},
		"a line points at the name the writer's note was filed under": {theirs, mine,
			map[string]string{"2026-03-09-park-after-3-auth-failures": "2026-03-09-park-after-3-auth-failures-2"},
			theirs + "- 2026-03-09 [[2026-03-09-park-after-3-auth-failures-2]] Park after 3 auth failures\n"},
		"a hub that links by id gets the line unchanged": {
			theirs, base + "- 2026-03-09 Park after 3 auth failures (01JNV3QK6Z8Y2M4T5R7W9X0ABC)\n", nil,
			theirs + "- 2026-03-09 Park after 3 auth failures (01JNV3QK6Z8Y2M4T5R7W9X0ABC)\n"},
	} {
		if got := mergeAppend(base, c.theirs, c.mine, c.renamed); got != c.want {
			t.Errorf("%s:\n%s\nwant:\n%s", name, got, c.want)
		}
	}
}

// stoppedPick builds a hub checkout from base, commits mine and then theirs from it, and leaves mine stopped in a
// cherry-pick onto theirs, as bin/ctx-promote leaves a worktree when it replays a commit that conflicts.
func stoppedPick(t *testing.T, base, theirs, mine map[string]string) string {
	t.Helper()
	dir := t.TempDir()
	commit := func(files map[string]string, msg string) {
		for p, c := range files {
			writeFile(t, filepath.Join(dir, p), c)
		}
		gitIn(t, dir, "add", ".")
		gitIn(t, dir, "commit", "-q", "-m", msg)
	}
	gitIn(t, dir, "init", "-q", "-b", "main")
	commit(base, "seed orbit hub")
	gitIn(t, dir, "checkout", "-q", "-b", "writer")
	commit(mine, "promote: Retry budget is 9 attempts")
	gitIn(t, dir, "checkout", "-q", "main")
	commit(theirs, "promote: Retry budget is 7 attempts")
	pick := exec.Command("git", "-C", dir, "cherry-pick", "writer")
	pick.Env = append(os.Environ(), gitIdentity...)
	if out, err := pick.CombinedOutput(); err == nil {
		t.Fatalf("the fixture's commits do not conflict: %s", out)
	}
	return dir
}

func retryNote(title, status, body string) string {
	return "---\nid: 01JNV3QK6Z8Y2M4T5R7W9X0ABC\ntitle: " + title + "\ndate: \"2026-03-02\"\nstatus: " + status + "\n---\n" + body
}

// Requirement: when the same note changed on both sides, ctx stops with the note, their text and this writer's
// text, discards nothing without the answer, and the answer "dispute" adds this writer's edit to the hub's note.
func TestSettleHoldsANoteBothSidesChangedUntilItsAnswer(t *testing.T) {
	syncHome(t)
	const note = "decisions/2026-03-02-retry-budget-is-7-attempts.md"
	theirs := retryNote("Retry budget is 7 attempts", "active", "Orbit sync retries a failed upload 7 times with jittered backoff, then parks the device.\n")
	mine := retryNote("Retry budget is 9 attempts", "active", "Orbit sync retries a failed upload 9 times, then parks the device.\n")
	dir := stoppedPick(t,
		map[string]string{"HUB.md": orbitHubMD, note: retryNote("Retry budget is 7 attempts", "active", "Orbit sync retries a failed upload 7 times, then parks the device.\n")},
		map[string]string{note: theirs}, map[string]string{note: mine})
	h := Hub{Name: "orbit"}
	now := time.Date(2026, 3, 10, 9, 0, 0, 0, time.UTC)

	ask, _, err := settle(h, dir, now)
	if err != nil || ask == nil || len(ask.Conflicts) != 1 {
		t.Fatalf("a note changed on both sides must ask: %v %+v", err, ask)
	}
	k := ask.Conflicts[0]
	if k.Note != note || k.Theirs != theirs || k.Mine != mine || strings.Join(k.Answers, " ") != "top theirs dispute" {
		t.Fatalf("the question lacks the note, both texts or the three answers: %+v", k)
	}
	if left, _ := unmergedPaths(dir); len(left) != 1 {
		t.Fatalf("the note was settled before its answer: %v", left)
	}

	if err := answerConflict(h, k.ID, "merge"); err == nil {
		t.Fatal("an answer the question does not offer was taken")
	}
	if err := answerConflict(h, k.ID, "dispute"); err != nil {
		t.Fatal(err)
	}
	if ask, _, err = settle(h, dir, now); err != nil || ask != nil {
		t.Fatalf("the answered note still asks: %v %+v", err, ask)
	}
	got, _ := os.ReadFile(filepath.Join(dir, note))
	want := retryNote("Retry budget is 7 attempts", "disputed", "Orbit sync retries a failed upload 7 times with jittered backoff, then parks the device.\n") +
		"\n## Dispute\n\n2026-03-10: this note was edited twice at the same time. The other edit reads:\n\n" +
		"Title: Retry budget is 9 attempts\n\nOrbit sync retries a failed upload 9 times, then parks the device.\n"
	if string(got) != want {
		t.Fatalf("the disputed note reads:\n%s\nwant:\n%s", got, want)
	}
}

// Requirement: ctx status and the pending list say why each commit waits and what clears it.
func TestWaitingCommitsSayWhyTheyWaitAndWhatClearsIt(t *testing.T) {
	url, _ := gitOrigin(t, map[string]string{"HUB.md": orbitHubMD, "timeline.md": "# Timeline\n"})
	syncHome(t, &Hub{Name: "orbit", Git: url, Mode: "editable"})
	h := Hub{Name: "orbit", Git: url, Mode: "editable"}.resolved()
	clone := h.Root()
	os.MkdirAll(filepath.Dir(clone), 0o755)
	gitIn(t, filepath.Dir(clone), "clone", "-q", url, clone)
	gitIn(t, clone, "checkout", "-q", "--detach", "origin/main")
	keep := func(file, subject, ref string) string {
		writeFile(t, filepath.Join(clone, "notes", file), "---\ntitle: "+subject+"\n---\n")
		gitIn(t, clone, "add", ".")
		gitIn(t, clone, "commit", "-q", "-m", "promote: "+subject)
		gitIn(t, clone, "update-ref", "refs/ctx/pending/orbit/"+ref, "HEAD")
		sha, _ := gitCmd(clone, "rev-parse", "HEAD")
		return sha
	}
	first := keep("chunks.md", "Chunks are hashed", "20260309-101500-411")
	second := keep("queue.md", "Parked devices keep their queue", "20260309-102000-562")

	expect := func(when string, want ...string) {
		t.Helper()
		if got := strings.Join(waitingText(waitingCommits(h)), "\n"); got != strings.Join(want, "\n") {
			t.Fatalf("%s, the pending list reads:\n%s\nwant:\n%s", when, got, strings.Join(want, "\n"))
		}
	}
	a, b := "  "+first[:7]+" promote: Chunks are hashed", "  "+second[:7]+" promote: Parked devices keep their queue"
	expect("before any push",
		a, "    waits: not pushed yet", "    clears: ctx-promote push orbit",
		b, "    waits: not pushed yet", "    clears: ctx-promote push orbit")

	if err := noteWait(h, "unreachable", "fatal: unable to access 'https://gitlab.example.com/sync/orbit.git/': Could not resolve host: gitlab.example.com"); err != nil {
		t.Fatal(err)
	}
	const unreachable = "    waits: the hub could not be reached: fatal: unable to access 'https://gitlab.example.com/sync/orbit.git/': Could not resolve host: gitlab.example.com"
	expect("after a push that could not reach the hub",
		a, unreachable, "    clears: ctx-promote push orbit",
		b, unreachable, "    clears: ctx-promote push orbit")

	if err := noteWait(h, "scan", ""); err != nil {
		t.Fatal(err)
	}
	const scan, cleared = "    waits: the scan found a problem in what would be pushed", "    clears: ctx-promote push orbit, which prints the scan's hits, once the scan passes"
	expect("after a scan hit", a, scan, cleared, b, scan, cleared)

	// The first commit asks about a note; the second is replayed after it, so it waits for the same answer.
	w := loadWaits("orbit")
	w.Commits[first] = waitRecord{Reason: "asks", Conflicts: []conflict{{ID: "45bc05d758d4", Note: "notes/chunks.md", Answers: []string{"top", "theirs", "dispute"}}}}
	if err := saveWaits("orbit", w); err != nil {
		t.Fatal(err)
	}
	expect("while the first commit asks",
		a, "    waits: notes/chunks.md changed on the hub and here", "    clears: ctx-promote resolve orbit 45bc05d758d4 top|theirs|dispute",
		b, "    waits: it is pushed after "+first[:7]+", which waits for an answer", "    clears: the answer "+first[:7]+" waits for")

	// Once the hub holds both commits nothing waits, and the record, which held note text, is gone.
	gitIn(t, clone, "push", "-q", "origin", "HEAD:refs/heads/main")
	gitIn(t, clone, "update-ref", "-d", "refs/ctx/pending/orbit/20260309-101500-411")
	gitIn(t, clone, "update-ref", "-d", "refs/ctx/pending/orbit/20260309-102000-562")
	if err := noteWait(h, "", ""); err != nil {
		t.Fatal(err)
	}
	expect("once both commits are on the hub")
	if _, err := os.Stat(waitsPath("orbit")); !os.IsNotExist(err) {
		t.Fatalf("the record of why commits wait is still there: %v", err)
	}
}

// Requirement: ctx status says why each commit waits and what clears it, under the hub's count, and how to take one back.
func TestStatusTextListsEachWaitingCommitUnderItsHub(t *testing.T) {
	lines := waitingLines(statusData{Hubs: []hubStatus{{Name: "orbit", Pending: 1, Waiting: []waitingCommit{{
		Commit: "7e3e9a6", Subject: "promote: Retry budget is 7 attempts", Reason: "refused",
		Why:    "the host refused the push: GitLab: You are not allowed to push code to protected branches on this project.",
		Clears: "ctx-promote push orbit, once the host allows the push"}}}}})
	want := "orbit: 1 commit pending\n  7e3e9a6 promote: Retry budget is 7 attempts\n" +
		"    waits: the host refused the push: GitLab: You are not allowed to push code to protected branches on this project.\n" +
		"    clears: ctx-promote push orbit, once the host allows the push\n" +
		"  no longer wanted, or its request was closed: ctx-promote drop orbit <commit>, which shows its text first"
	if got := strings.Join(lines, "\n"); got != want {
		t.Fatalf("status reads:\n%s\nwant:\n%s", got, want)
	}
}

// Requirement: when git cannot compare what waits with the hub's branch, ctx pending and ctx status say that commits wait
// and why ctx cannot list them. They name what else waits as before, and offer to take a note back only where they name
// one. Set to a branch the host does not have, a hub gives git nothing to compare with.
func TestBothListsSayWhyTheyCannotListWhatWaits(t *testing.T) {
	const kept, other = "refs/ctx/pending/orbit/20260309-101500-411", "refs/ctx/pending/orbit/20260309-111500-512"
	const takeBack = "  no longer wanted, or its request was closed: ctx-promote drop orbit <commit>, which shows its text first\n"
	const anyWords = "(its own words)" // git's differ with its version and with what is wrong
	unlisted := func(commits, branch, git string) string {
		return "  ctx cannot list " + commits + "\n    waits: git cannot compare what waits here with the hub's branch " + branch + " (git says fatal: " + git +
			")\n    clears: ctx sync --hub orbit, which fetches that branch; if the hub has another one, set it first: ctx hub set orbit branch=<name>\n"
	}
	missing := func(refs string) string {
		return "ambiguous argument '" + refs + "': unknown revision or path not in the working tree."
	}
	keep := func(t *testing.T, clone, ref string) string {
		return keepNote(t, clone, ref, "Retry budget is 7 attempts")[:7]
	}
	trunk := func(t *testing.T) { hubDo(t, "set", "orbit", "branch=trunk") }
	for name, c := range map[string]func(t *testing.T, clone string) (want string){
		"kept as pending": func(t *testing.T, clone string) string {
			keep(t, clone, kept)
			trunk(t)
			return "orbit: 1 commit pending\n" + unlisted("1 commit", "trunk", missing("origin/trunk.."+kept))
		},
		"the hub is read-only too": func(t *testing.T, clone string) string {
			keep(t, clone, kept)
			trunk(t)
			hubDo(t, "set", "orbit", "mode=read-only")
			return "orbit: 1 commit pending\n" + unlisted("1 commit", "trunk", missing("origin/trunk.."+kept))
		},
		"one is in a request": func(t *testing.T, clone string) string {
			keep(t, clone, kept)
			keep(t, clone, "refs/ctx/request/orbit/20260309-111500-512")
			trunk(t)
			return "orbit: 2 commits pending\n" + unlisted("2 commits", "trunk", missing("origin/trunk.."+kept))
		},
		"a session has not published another": func(t *testing.T, clone string) string {
			keep(t, clone, kept)
			checkout := filepath.Join(localCtxDir(), "promote", "orbit-20260309-111500-512")
			sha := commitNote(t, clone, checkout, "Uploads resume")[:7]
			trunk(t)
			// git names the checkout by its real path, and a scratch folder on macOS is behind a symbolic link.
			real, err := filepath.EvalSymlinks(checkout)
			if err != nil {
				t.Fatal(err)
			}
			return "orbit: 2 commits pending\n" + unlisted("1 commit", "trunk", missing("origin/trunk.."+kept)) + "  " + sha + " promote: Uploads resume\n" +
				"    waits: the session that wrote it has not pushed it yet; if that session is still open, finish there\n    clears: ctx-promote publish orbit '" + real + "' main\n" + takeBack
		},
		"git cannot read one of two": func(t *testing.T, clone string) string {
			sha := keep(t, clone, kept)
			writeFile(t, filepath.Join(clone, ".git", filepath.FromSlash(other)), strings.Repeat("a", 40)+"\n")
			return "orbit: 2 commits pending\n" + unlisted("1 commit", "main", anyWords) +
				"  " + sha + " promote: Retry budget is 7 attempts\n    waits: not pushed yet\n    clears: ctx-promote push orbit\n" + takeBack
		},
		"git cannot read the clone": func(t *testing.T, clone string) string {
			keep(t, clone, kept)
			writeFile(t, filepath.Join(clone, ".git", "HEAD"), "no branch\n")
			return "orbit: some commits may wait to be pushed\n" + unlisted("the commits", "main", anyWords)
		},
		"git cannot read the clone, and a session has a checkout of it": func(t *testing.T, clone string) string {
			commitNote(t, clone, filepath.Join(localCtxDir(), "promote", "orbit-20260309-111500-512"), "Uploads resume")
			writeFile(t, filepath.Join(clone, ".git", "HEAD"), "no branch\n")
			return "orbit: some commits may wait to be pushed\n" + unlisted("the commits", "main", anyWords)
		},
		"the host renamed its branch, and a sync fetched it": func(t *testing.T, clone string) string {
			sha := keep(t, clone, kept)
			origin, _ := gitCmd(clone, "remote", "get-url", "origin")
			gitIn(t, strings.TrimPrefix(origin, "file://"), "branch", "-m", "main", "trunk")
			trunk(t)
			if got := pendingList(t); !strings.Contains(got, "\n  ctx cannot list 1 commit\n") || !strings.Contains(got, "\n    clears: ctx sync --hub orbit, ") {
				t.Errorf("before the sync ctx pending reads:\n%s", got)
			}
			syncOnly(t, true)
			return "orbit: 1 commit pending\n  " + sha + " promote: Retry budget is 7 attempts\n    waits: not pushed yet\n    clears: ctx-promote push orbit\n" + takeBack
		},
		"the branch is put right": func(t *testing.T, clone string) string {
			sha := keep(t, clone, kept)
			trunk(t)
			hubDo(t, "set", "orbit", "branch=main")
			return "orbit: 1 commit pending\n  " + sha + " promote: Retry budget is 7 attempts\n    waits: not pushed yet\n    clears: ctx-promote push orbit\n" + takeBack
		},
	} {
		t.Run(name, func(t *testing.T) {
			want := c(t, orbitClone(t))
			for what, got := range map[string]string{"ctx pending": pendingList(t), "ctx status": statusList(t)} {
				if strings.Contains(want, anyWords) {
					got = regexp.MustCompile(`\(git says fatal: .+\)\n`).ReplaceAllString(got, "(git says fatal: "+anyWords+")\n")
				}
				if got != want {
					t.Errorf("%s reads:\n%s\nwant:\n%s", what, got, want)
				}
			}
		})
	}
}

// Requirement: a push that fails while git cannot compare what waits with the hub's branch forgets neither why the other
// commits wait nor an answer the person gave, so the lists are right again once the branch is.
func TestAPushKeepsTheReasonsOfCommitsItCannotRead(t *testing.T) {
	keepNote(t, orbitClone(t), "refs/ctx/pending/orbit/20260309-101500-411", "Retry budget is 7 attempts")
	note := func(reason, detail string) {
		if err := noteWait(registeredOrbit(t), reason, detail); err != nil {
			t.Fatal(err)
		}
	}
	note("refused", "Every commit must name its ticket")
	w := loadWaits("orbit")
	w.Answers["45bc05d758d4"] = "top"
	if err := saveWaits("orbit", w); err != nil {
		t.Fatal(err)
	}
	before := pendingList(t)
	hubDo(t, "set", "orbit", "branch=trunk")
	note("unreachable", "fatal: couldn't find remote ref trunk")
	hubDo(t, "set", "orbit", "branch=main")
	if got := pendingList(t); got != before || !strings.Contains(before, "the host refused the push: Every commit must name its ticket") {
		t.Errorf("ctx pending reads:\n%s\nwas:\n%s", got, before)
	}
	if got := loadWaits("orbit").Answers["45bc05d758d4"]; got != "top" {
		t.Errorf("the answer reads %q", got)
	}
}

// Requirement: the JSON of both lists gives such commits one row, with how many wait and no commit id, so that a session
// that reads it does not take the hub for one where nothing waits.
func TestTheJSONOfBothListsCountsWhatTheyCannotList(t *testing.T) {
	clone := orbitClone(t)
	keepNote(t, clone, "refs/ctx/pending/orbit/20260309-101500-411", "Retry budget is 7 attempts")
	keepNote(t, clone, "refs/ctx/pending/orbit/20260309-111500-512", "Uploads resume")
	hubDo(t, "set", "orbit", "branch=trunk")
	var rows []waitingCommit
	if err := json.Unmarshal([]byte(pendingList(t, "--json")), &rows); err != nil {
		t.Fatal(err)
	}
	if len(rows) != 1 || rows[0].Hub != "orbit" || rows[0].Reason != "unlisted" || rows[0].Count != 2 || rows[0].Commit != "" || !strings.Contains(rows[0].Why, "origin/trunk") {
		t.Fatalf("ctx pending --json reads %+v", rows)
	}
	db, m, err := openFromFlag("")
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for _, h := range status(db.DB, m, time.Now(), t.TempDir()).Hubs {
		if h.Name == "orbit" && (h.Pending != 2 || len(h.Waiting) != 1 || h.Waiting[0].Count != 2) {
			t.Errorf("ctx status --json counts %d commits pending: %+v", h.Pending, h.Waiting)
		}
	}
}

// Requirement: in a folder the person works in themselves, no ref says how many commits wait. When git cannot compare the
// folder with the hub's branch, both lists say that some may wait. They stay silent about a folder without that branch
// when the host has it, because ctx commits on no other, and about a commit the person's own rebase replaced.
func TestBothListsSayWhenTheyCannotReadAFolderOfThePersonsOwn(t *testing.T) {
	for name, c := range map[string]struct {
		before func(t *testing.T, own string)
		want   func(own, sha string) string
	}{
		"the host has no such branch": {
			before: func(t *testing.T, _ string) { hubDo(t, "set", "orbit", "branch=trunk") },
			want: func(_, _ string) string {
				return "orbit: some commits may wait to be pushed\n  ctx cannot list the commits\n" +
					"    waits: git cannot compare what waits here with the hub's branch trunk (git says fatal: ambiguous argument 'origin/trunk..refs/heads/trunk': unknown revision or path not in the working tree.)\n" +
					"    clears: ctx sync --hub orbit, which fetches that branch; if the hub has another one, set it first: ctx hub set orbit branch=<name>\n"
			}},
		"only the host has the branch": {before: func(t *testing.T, own string) { gitIn(t, own, "branch", "-m", "main", "draft") }},
		"git deleted the commit a rebase replaced": {
			before: func(t *testing.T, _ string) {
				w := loadWaits("orbit")
				w.Requests[ownRequest] = requestRecord{Branch: "ctx/carol/1", Tip: strings.Repeat("a", 40), Target: "main"}
				if err := saveWaits("orbit", w); err != nil {
					t.Fatal(err)
				}
			},
			want: func(_, sha string) string {
				return "orbit: 1 commit not pushed\n  " + sha + " promote: Uploads resume\n    waits: not pushed yet\n    clears: ctx-promote push orbit\n" +
					"  no longer wanted, or its request was closed: ctx-promote drop orbit <commit>, which shows its text first\n"
			}},
	} {
		t.Run(name, func(t *testing.T) {
			url, _ := gitOrigin(t, map[string]string{"HUB.md": orbitHubMD, "timeline.md": "# Timeline\n"})
			t.Setenv("HOME", t.TempDir())
			own := filepath.Join(t.TempDir(), "orbit")
			hubDo(t, "add", url, "--name", "orbit", "--path", own, "--editable")
			writeAndCommitAs(t, own, "Carol Reyes", "carol@example.com", "promote: Uploads resume", map[string]string{"notes/uploads.md": "An upload resumes.\n"})
			sha, _ := gitCmd(own, "rev-parse", "HEAD")
			c.before(t, own)
			pending, status := "nothing pending\n", ""
			if c.want != nil {
				status = c.want(own, sha[:7])
				pending = status
			}
			if got := pendingList(t); got != pending {
				t.Errorf("ctx pending reads:\n%s\nwant:\n%s", got, pending)
			}
			if got := statusList(t); got != status {
				t.Errorf("ctx status reads:\n%s\nwant:\n%s", got, status)
			}
		})
	}
}

// Requirement: ctx pending and ctx status also list a commit that only a session's checkout under ~/.config/ctx/promote
// holds, with the command that publishes it, so the note stays in sight when its session ended before its cleanup. The
// plugin's tests/test_two_writers.sh runs the command.
func TestBothListsNameACommitItsSessionNeverPublished(t *testing.T) {
	const id = "20260309-101500-411"
	row := func(sha, title, waits, clears string) string {
		return "  " + sha + " promote: " + title + "\n    waits: " + waits + "\n    clears: " + clears + "\n"
	}
	const open = "the session that wrote it has not pushed it yet; if that session is still open, finish there"
	const takeBack = "  no longer wanted, or its request was closed: ctx-promote drop orbit <commit>, which shows its text first\n"
	for name, c := range map[string]struct {
		before func(t *testing.T, clone, checkout string)
		want   func(t *testing.T, clone, sha, publish string) string // nil when nothing is listed
	}{
		"its session ended": {want: func(_ *testing.T, _, sha, publish string) string {
			return "orbit: 1 commit pending\n" + row(sha, "Retry budget is 7 attempts", open, publish)
		}},
		"a second commit in the same checkout": {
			before: func(t *testing.T, _, checkout string) {
				writeAndCommitAs(t, checkout, "Carol Reyes", "carol@example.com", "promote: Uploads resume", map[string]string{"notes/uploads.md": "An upload resumes.\n"})
			},
			want: func(t *testing.T, clone, sha, publish string) string {
				second, _ := gitCmd(filepath.Join(localCtxDir(), "promote", "orbit-"+id), "rev-parse", "HEAD")
				return "orbit: 2 commits pending\n" + row(sha, "Retry budget is 7 attempts", open, publish) + row(second[:7], "Uploads resume", open, publish)
			}},
		"another note is kept as pending": {
			before: func(t *testing.T, clone, _ string) {
				keepNote(t, clone, "refs/ctx/pending/orbit/20260309-091200-288", "Uploads resume")
			},
			want: func(t *testing.T, clone, sha, publish string) string {
				kept, _ := gitCmd(clone, "rev-parse", "refs/ctx/pending/orbit/20260309-091200-288")
				return "orbit: 2 commits pending\n" + row(kept[:7], "Uploads resume", "not pushed yet", "ctx-promote push orbit") + row(sha, "Retry budget is 7 attempts", open, publish)
			}},
		"published": {before: func(t *testing.T, _, checkout string) { gitIn(t, checkout, "push", "-q", "origin", "HEAD:main") }},
	} {
		t.Run(name, func(t *testing.T) {
			clone := orbitClone(t)
			checkout := filepath.Join(localCtxDir(), "promote", "orbit-"+id)
			sha := commitNote(t, clone, checkout, "Retry budget is 7 attempts")[:7]
			// git names the checkout by its real path, and a scratch folder on macOS is behind a symbolic link.
			real, err := filepath.EvalSymlinks(checkout)
			if err != nil {
				t.Fatal(err)
			}
			if c.before != nil {
				c.before(t, clone, checkout)
			}
			pending, status := "nothing pending\n", ""
			if c.want != nil {
				status = c.want(t, clone, sha, "ctx-promote publish orbit '"+real+"' main") + takeBack
				pending = status
			}
			if got := pendingList(t); got != pending {
				t.Errorf("ctx pending reads:\n%s\nwant:\n%s", got, pending)
			}
			if got := statusList(t); got != status {
				t.Errorf("ctx status reads:\n%s\nwant:\n%s", got, status)
			}
		})
	}
}

// Requirement: when git cannot read the checkout in which a session wrote a note, ctx pending
// and ctx status say that a note may wait there and why ctx cannot list it, and name what else waits as before. What they
// say to do takes the line away. A folder that is no session's checkout of this hub gives no line.
func TestBothListsSayWhenTheyCannotReadASessionsCheckout(t *testing.T) {
	const id, other = "orbit-20260309-101500-411", "orbit-20260309-091200-288"
	const anyWords = "(its own words)" // git's differ with its version and with what is wrong
	record := func(clone, file string) string { return filepath.Join(clone, ".git", "worktrees", id, file) }
	remove := func(t *testing.T, path string) {
		t.Helper()
		if err := os.RemoveAll(path); err != nil {
			t.Fatal(err)
		}
	}
	row := func(promote, why string) string {
		return "  a note may wait where ctx cannot list it\n    waits: git cannot read a session's checkout (" + why + ")\n" +
			"    clears: copy any note you still want out of " + filepath.Join(promote, id) + ", then delete that folder\n"
	}
	const head, gitSays, noRecord = "orbit: some commits may wait to be pushed\n", "git says fatal: " + anyWords, "the hub's clone has no record of " + id
	for name, c := range map[string]struct {
		damage func(t *testing.T, clone, promote string)
		want   func(t *testing.T, clone, promote string) string // nil when nothing is listed
	}{
		"its commit is gone": {
			damage: func(t *testing.T, clone, _ string) { writeFile(t, record(clone, "HEAD"), strings.Repeat("a", 40)+"\n") },
			want:   func(_ *testing.T, _, promote string) string { return head + row(promote, gitSays) }},
		"a crash left its HEAD empty": {
			damage: func(t *testing.T, clone, _ string) { writeFile(t, record(clone, "HEAD"), "") },
			want:   func(_ *testing.T, _, promote string) string { return head + row(promote, gitSays) }},
		"a crash left git's record of its folder empty": {
			damage: func(t *testing.T, clone, _ string) { writeFile(t, record(clone, "gitdir"), "") },
			want:   func(_ *testing.T, _, promote string) string { return head + row(promote, noRecord) }},
		"another session's cleanup pruned that record": {
			damage: func(t *testing.T, clone, _ string) {
				writeFile(t, record(clone, "gitdir"), "")
				gitIn(t, clone, "worktree", "prune")
			},
			want: func(_ *testing.T, _, promote string) string { return head + row(promote, noRecord) }},
		"git reads another checkout": {
			damage: func(t *testing.T, clone, promote string) {
				commitNote(t, clone, filepath.Join(promote, other), "Uploads resume")
				writeFile(t, record(clone, "HEAD"), strings.Repeat("a", 40)+"\n")
			},
			want: func(_ *testing.T, _, promote string) string {
				sha, _ := gitCmd(filepath.Join(promote, other), "rev-parse", "HEAD")
				return "orbit: 1 commit pending\n  " + sha[:7] + " promote: Uploads resume\n" +
					"    waits: the session that wrote it has not pushed it yet; if that session is still open, finish there\n" +
					"    clears: ctx-promote publish orbit '" + filepath.Join(promote, other) + "' main\n" + row(promote, gitSays) +
					"  no longer wanted, or its request was closed: ctx-promote drop orbit <commit>, which shows its text first\n"
			}},
		"the folder of the checkouts is no folder": {
			damage: func(t *testing.T, _, promote string) {
				remove(t, promote)
				writeFile(t, promote, "")
			},
			want: func(_ *testing.T, _, promote string) string {
				return head + "  a note may wait where ctx cannot list it\n    waits: ctx cannot look into the sessions' checkouts (" + anyWords + ")\n" +
					"    clears: make " + filepath.Join(localCtxDir(), "promote") + " a folder you can read\n"
			}},
		"only folders of another hub and of a replay are left": {
			damage: func(t *testing.T, clone, promote string) {
				gitIn(t, clone, "worktree", "remove", "--force", filepath.Join(promote, id))
				for _, d := range []string{"orbit-east-20260309-101500-411", "orbit-retry-20260309-101500-411"} {
					writeFile(t, filepath.Join(promote, d, "timeline.md"), "# Timeline\n")
				}
			}},
	} {
		t.Run(name, func(t *testing.T) {
			clone := orbitClone(t)
			promote := filepath.Join(localCtxDir(), "promote")
			commitNote(t, clone, filepath.Join(promote, id), "Retry budget is 7 attempts")
			// git names the checkout by its real path, and a scratch folder on macOS is behind a symbolic link.
			promote, err := filepath.EvalSymlinks(promote)
			if err != nil {
				t.Fatal(err)
			}
			c.damage(t, clone, promote)
			pending, status := "nothing pending\n", ""
			if c.want != nil {
				status = c.want(t, clone, promote)
				pending = status
			}
			words := regexp.MustCompile(`(git says fatal: |sessions' checkouts \()[^)]+\)\n`)
			if got := words.ReplaceAllString(pendingList(t), "${1}"+anyWords+")\n"); got != pending {
				t.Errorf("ctx pending reads:\n%s\nwant:\n%s", got, pending)
			}
			if got := words.ReplaceAllString(statusList(t), "${1}"+anyWords+")\n"); got != status {
				t.Errorf("ctx status reads:\n%s\nwant:\n%s", got, status)
			}
			if c.want == nil {
				return
			}
			var rows []waitingCommit
			if err := json.Unmarshal([]byte(pendingList(t, "--json")), &rows); err != nil {
				t.Fatal(err)
			}
			if last := rows[len(rows)-1]; last.Hub != "orbit" || last.Reason != "unreadable" || last.Commit != "" {
				t.Errorf("ctx pending --json gives the checkout %+v", last)
			}
			if dirExists(promote) {
				remove(t, filepath.Join(promote, id))
				remove(t, filepath.Join(promote, other))
			} else {
				remove(t, promote)
			}
			if got, status := pendingList(t), statusList(t); got != "nothing pending\n" || status != "" {
				t.Errorf("after the folder went, ctx pending reads:\n%s\nand ctx status:\n%s", got, status)
			}
		})
	}
}

// Requirement: ctx pending and ctx status also list what waits in a hub that was made read-only meanwhile. Where a commit
// needs a push, its lines say that the hub must be made editable first, and the command does that too. A commit whose
// request merges on the host needs neither. The plugin's tests/test_two_writers.sh runs the commands.
func TestBothListsNameWhatWaitsInAHubMadeReadOnly(t *testing.T) {
	const id = "20260309-101500-411"
	const editable = "ctx hub set orbit mode=editable && "
	const first = " (the hub is read-only: it must be made editable before this can be pushed)"
	const takeBack = "  no longer wanted, or its request was closed: " + editable + "ctx-promote drop orbit <commit>, which shows its text first\n"
	pending := func(t *testing.T, clone string) string {
		return keepNote(t, clone, "refs/ctx/pending/orbit/"+id, "Retry budget is 7 attempts")
	}
	record := func(t *testing.T, change func(w *waits)) {
		w := loadWaits("orbit")
		change(&w)
		if err := saveWaits("orbit", w); err != nil {
			t.Fatal(err)
		}
	}
	request := func(rec requestRecord) func(t *testing.T, clone string) string {
		return func(t *testing.T, clone string) string {
			sha := keepNote(t, clone, "refs/ctx/request/orbit/"+id, "Retry budget is 7 attempts")
			rec.Branch, rec.Target, rec.Tip = "ctx/carol/1", "main", sha
			rec.Host, rec.URL, rec.Open = "gitlab", "https://gitlab.example.com/sync/orbit/-/merge_requests/14", true
			record(t, func(w *waits) { w.Requests[id] = rec })
			return sha
		}
	}
	for name, c := range map[string]struct {
		keep                func(t *testing.T, clone string) (sha string)
		head, waits, clears string
	}{
		"kept as pending": {pending, "1 commit pending", "not pushed yet" + first, editable + "ctx-promote push orbit"},
		"its session ended before the push": {func(t *testing.T, clone string) string {
			return commitNote(t, clone, filepath.Join(localCtxDir(), "promote", "orbit-"+id), "Retry budget is 7 attempts")
		}, "1 commit pending", "the session that wrote it has not pushed it yet; if that session is still open, finish there" + first,
			editable + "ctx-promote publish orbit 'CHECKOUT' main"},
		"it asks about a note both sides changed": {func(t *testing.T, clone string) string {
			sha := pending(t, clone)
			record(t, func(w *waits) {
				w.Commits[sha] = waitRecord{Reason: "asks", Conflicts: []conflict{{ID: "45bc05d758d4", Note: "notes/a.md", Answers: []string{"top", "theirs"}},
					{ID: "5c6d7e8f9a0b", Note: "notes/b.md", Answers: []string{"top", "theirs"}}}}
			})
			return sha
		}, "1 commit pending", "notes/a.md and notes/b.md changed on the hub and here" + first,
			editable + "ctx-promote resolve orbit 45bc05d758d4 top|theirs; ctx-promote resolve orbit 5c6d7e8f9a0b top|theirs"},
		"in a request that no longer merges": {request(requestRecord{Conflicted: true}), "1 commit in a request",
			"merge request https://gitlab.example.com/sync/orbit/-/merge_requests/14 no longer merges into main: the hub changed" + first,
			editable + "ctx-promote push orbit, which rebases ctx's own branch ctx/carol/1 and updates the request"},
		"in a request": {request(requestRecord{}), "1 commit in a request",
			"in merge request https://gitlab.example.com/sync/orbit/-/merge_requests/14 until main holds it", "the merge request merging on the host"},
	} {
		t.Run(name, func(t *testing.T) {
			sha := c.keep(t, orbitClone(t))
			hubDo(t, "set", "orbit", "mode=read-only")
			// git names a checkout by its real path, and a scratch folder on macOS is behind a symbolic link.
			real, err := filepath.EvalSymlinks(localCtxDir())
			if err != nil {
				t.Fatal(err)
			}
			want := "orbit: " + c.head + "\n  " + sha[:7] + " promote: Retry budget is 7 attempts\n    waits: " + c.waits +
				"\n    clears: " + strings.Replace(c.clears, "CHECKOUT", filepath.Join(real, "promote", "orbit-"+id), 1) + "\n" + takeBack
			for what, got := range map[string]string{"ctx pending": pendingList(t), "ctx pending --hub orbit": pendingList(t, "--hub", "orbit"), "ctx status": statusList(t)} {
				if got != want {
					t.Errorf("%s reads:\n%s\nwant:\n%s", what, got, want)
				}
			}
		})
	}
}

// Requirement: a read-only hub in a folder of the person's own can be any repository they work in, so neither list names
// the commits they make there. Only the ones ctx tried to push for them before stay in sight.
func TestAReadOnlyFolderOfThePersonsOwnListsOnlyWhatCtxTriedToPush(t *testing.T) {
	url, _ := gitOrigin(t, map[string]string{"HUB.md": orbitHubMD, "timeline.md": "# Timeline\n"})
	t.Setenv("HOME", t.TempDir())
	own := filepath.Join(t.TempDir(), "orbit")
	hubDo(t, "add", url, "--name", "orbit", "--path", own, "--editable")
	commit := func(subject, file string) string {
		writeAndCommitAs(t, own, "Carol Reyes", "carol@example.com", subject, map[string]string{file: "Text.\n"})
		sha, _ := gitCmd(own, "rev-parse", "HEAD")
		return sha[:7]
	}
	tried := commit("promote: Uploads resume", "notes/uploads.md")
	if err := noteWait(registeredOrbit(t), "moved", ""); err != nil {
		t.Fatal(err)
	}
	hubDo(t, "set", "orbit", "mode=read-only")
	commit("Try another layout", "draft.md")
	want := "orbit: 1 commit not pushed\n  " + tried + " promote: Uploads resume\n" +
		"    waits: the hub's branch moved, and ctx never pulls a checkout of your own (the hub is read-only: it must be made editable before this can be pushed)\n" +
		"    clears: git pull in " + own + ", then ctx hub set orbit mode=editable && ctx-promote push orbit\n" +
		"  no longer wanted, or its request was closed: ctx hub set orbit mode=editable && ctx-promote drop orbit <commit>, which shows its text first\n"
	if got := pendingList(t); got != want {
		t.Errorf("ctx pending reads:\n%s\nwant:\n%s", got, want)
	}
	if got := statusList(t); got != want {
		t.Errorf("ctx status reads:\n%s\nwant:\n%s", got, want)
	}

	if err := os.Remove(waitsPath("orbit")); err != nil {
		t.Fatal(err)
	}
	if got, status := pendingList(t), statusList(t); got != "nothing pending\n" || status != "" {
		t.Errorf("with nothing ctx tried to push, ctx pending reads:\n%s\nand ctx status:\n%s", got, status)
	}
}

// Requirement: a request leaves both lists once the hub's branch holds its note, also when the hub was made read-only
// after the request opened. A squash on the host shows only when a sync compares the texts.
func TestAMergedRequestLeavesTheListsOfAReadOnlyHub(t *testing.T) {
	clone := orbitClone(t)
	const ref = "refs/ctx/request/orbit/20260309-101500-411"
	sha := keepNote(t, clone, ref, "Retry budget is 7 attempts")
	w := loadWaits("orbit")
	w.Requests["20260309-101500-411"] = requestRecord{Branch: "ctx/carol/1", Tip: sha, Target: "main"}
	if err := saveWaits("orbit", w); err != nil {
		t.Fatal(err)
	}
	hubDo(t, "set", "orbit", "mode=read-only")
	if got := pendingList(t); !strings.HasPrefix(got, "orbit: 1 commit in a request\n") {
		t.Fatalf("before the merge ctx pending reads:\n%s", got)
	}
	squash := filepath.Join(t.TempDir(), "squash")
	gitIn(t, clone, "worktree", "add", "-q", "--detach", squash, "origin/main")
	gitIn(t, squash, "merge", "-q", "--squash", sha)
	gitIn(t, squash, "commit", "-q", "-m", "Retry budget is 7 attempts (squashed)")
	gitIn(t, squash, "push", "-q", "origin", "HEAD:main")
	syncOnly(t, true)
	if got, status := pendingList(t), statusList(t); got != "nothing pending\n" || status != "" {
		t.Errorf("after the merge ctx pending reads:\n%s\nand ctx status:\n%s", got, status)
	}
}

// Requirement: only the lists read a read-only hub. The steps bin/ctx-promote runs, which push and drop, refuse it.
func TestTheStepsOfAPushRefuseAReadOnlyHub(t *testing.T) {
	clone := orbitClone(t)
	sha := keepNote(t, clone, "refs/ctx/pending/orbit/20260309-101500-411", "Retry budget is 7 attempts")
	hubDo(t, "set", "orbit", "mode=read-only")
	before := pendingList(t)
	for _, step := range [][]string{{"note", "--reason", "unreachable"}, {"drop", sha, "here"}, {"request", "sweep"}, {"settle", "--dir", clone}} {
		if code, err := pendingCommand(append(step, "--hub", "orbit")); code != 2 || err == nil || !strings.Contains(err.Error(), "no editable git hub named orbit") {
			t.Errorf("ctx pending %s on a read-only hub: %d %v", step[0], code, err)
		}
	}
	if got := pendingList(t); got != before {
		t.Errorf("the list changed:\n%s\nwas:\n%s", got, before)
	}
}

// Requirement: a push that was cut off leaves a copy of a kept commit in a checkout bin/ctx-promote made for the replay.
// Neither list names the copy beside its original: publishing it would open a second request for one note. A hub whose
// own name ends in such a word still has its sessions' notes listed.
func TestTheListsLeaveOutCopiesOfKeptCommits(t *testing.T) {
	clone := orbitClone(t)
	keepNote(t, clone, "refs/ctx/pending/orbit/20260309-091200-288", "Uploads resume")
	before := pendingList(t)
	for _, step := range []string{"retry-20260309-101500-411", "request-20260309-101500-411-1", "drop-20260309-101500-411"} {
		commitNote(t, clone, filepath.Join(localCtxDir(), "promote", "orbit-"+step), "Copy of "+step)
	}
	if got := pendingList(t); got != before || !strings.HasPrefix(before, "orbit: 1 commit pending\n") {
		t.Errorf("ctx pending reads:\n%s\nwant:\n%s", got, before)
	}

	url, _ := gitCmd(clone, "remote", "get-url", "origin")
	hubDo(t, "add", url, "--name", "orbit-retry", "--editable")
	commitNote(t, filepath.Join(hubsDir(), "orbit-retry"), filepath.Join(localCtxDir(), "promote", "orbit-retry-20260309-111500-512"), "Backoff is jittered")
	if got := pendingList(t); !strings.Contains(got, "\norbit-retry: 1 commit pending\n") {
		t.Errorf("ctx pending leaves out the note of hub orbit-retry:\n%s", got)
	}
}

// Requirement: the list says that ctx-promote drop shows a waiting commit's text first. For a commit only its session's
// checkout holds, it shows the text and the two commands that take the note back, and it drops nothing itself.
func TestDropShowsWhatTakesBackACommitItsSessionNeverPublished(t *testing.T) {
	clone := orbitClone(t)
	checkout := filepath.Join(localCtxDir(), "promote", "orbit-20260309-101500-411")
	sha := commitNote(t, clone, checkout, "Retry budget is 7 attempts")[:7]
	real, err := filepath.EvalSymlinks(checkout)
	if err != nil {
		t.Fatal(err)
	}
	listed := pendingList(t)
	h := registeredOrbit(t)
	lines, err := dropCommand(h, []string{sha}, "", "")
	got := strings.Join(lines, "\n")
	for _, want := range []string{"\n    Retry budget is 7 attempts, then the device parks.\n",
		"once the session that wrote it is over:\n  ctx-promote cleanup orbit '" + real + "'\n  ctx-promote drop orbit " + sha + " here"} {
		if err != nil || !strings.Contains(got, want) {
			t.Errorf("the offer lacks %q (%v):\n%s", want, err, got)
		}
	}
	for _, answer := range []string{"here", "host", "branch"} {
		if _, err := dropCommand(h, []string{sha, answer}, "deleted", ""); err == nil || !strings.Contains(err.Error(), "ctx-promote drop orbit "+sha+" prints") {
			t.Errorf("the answer %s does not say what to do instead: %v", answer, err)
		}
	}
	if got := pendingList(t); got != listed || !strings.Contains(listed, sha) {
		t.Errorf("the list changed:\n%s\nwas:\n%s", got, listed)
	}
}

// pendingList is what ctx pending prints.
func pendingList(t *testing.T, flags ...string) string {
	t.Helper()
	var out bytes.Buffer
	pendingOut = &out
	defer func() { pendingOut = os.Stdout }()
	if code, err := pendingCommand(flags); code != 0 || err != nil {
		t.Fatalf("ctx pending: %d %v", code, err)
	}
	return out.String()
}

// statusList is the lines ctx status prints about waiting commits, read from the installed index.
func statusList(t *testing.T) string {
	t.Helper()
	db, m, err := openFromFlag("")
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var out strings.Builder
	for _, l := range waitingLines(status(db.DB, m, time.Now(), t.TempDir())) {
		out.WriteString(l + "\n")
	}
	return out.String()
}

func registeredOrbit(t *testing.T) Hub {
	t.Helper()
	for _, h := range resolvedHubs() {
		if h.Name == "orbit" {
			return h
		}
	}
	t.Fatal("hub orbit is not registered")
	return Hub{}
}
