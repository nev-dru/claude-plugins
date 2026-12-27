package main

import (
	"maps"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// The tests here hold the content-level facts of the review path, the change that lets a note reach a hub whose
// branch takes no direct push: how a host's refusal is read, how a request is named, what a host's answer to a
// push says, and where a request's commits stand against the hub's branch. The plugin's
// tests/test_review_path.sh owns the journeys through bin/ctx-promote on a GitLab-shaped, a GitHub-shaped and a
// plain host. The hosts' words below are the ones they print.

// Requirement: a refusal is classified from the host's own message, never from the hub's address. GitLab says
// "You are not allowed to push code to protected branches"; GitHub says GH006 or GH013.
func TestProtectedRefusalIsReadFromTheHostsOwnWords(t *testing.T) {
	for name, c := range map[string]struct {
		words, host string
		protected   bool
	}{
		"GitLab, a Developer pushing to a protected branch": {
			"GitLab: You are not allowed to push code to protected branches on this project.", "gitlab", true},
		"GitHub, a branch protection rule": {
			"error: GH006: Protected branch update failed for refs/heads/main. error: Changes must be made through a pull request.", "github", true},
		"GitHub, a ruleset": {
			"error: GH013: Repository rule violations found for refs/heads/main. Review all repository rules at https://github.com/acme/orbit/rules?ref=refs%2Fheads%2Fmain - Changes must be made through a pull request.", "github", true},
		"Gitea, a protected branch": {
			"Gitea: Not allowed to push to protected branch main", "", true},
		"GitLab, a Reporter who may push nothing": {
			"GitLab: You are not allowed to push code to this project.", "", false},
		"GitHub, a file over the size limit": {
			"error: GH001: Large files detected. You may want to try Git Large File Storage - https://git-lfs.github.com.", "", false},
		"a hook of the hub's own": {
			"error: hook declined to update refs/heads/main", "", false},
	} {
		if host, protected := protectedRefusal(c.words); host != c.host || protected != c.protected {
			t.Errorf("%s: read as host %q, protected %v; want host %q, protected %v", name, host, protected, c.host, c.protected)
		}
	}
}

// writerRepo is a checkout whose main holds a hub, with HEAD detached on it, as one of ctx's worktrees is.
func writerRepo(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	gitIn(t, dir, "init", "-q", "-b", "main")
	writeFile(t, filepath.Join(dir, "HUB.md"), orbitHubMD)
	writeFile(t, filepath.Join(dir, "timeline.md"), "# Timeline\n")
	gitIn(t, dir, "add", ".")
	gitIn(t, dir, "commit", "-q", "-m", "seed orbit hub")
	gitIn(t, dir, "checkout", "-q", "--detach", "main")
	return dir
}

// writeAndCommitAs commits files in dir as that author.
func writeAndCommitAs(t *testing.T, dir, name, email, subject string, files map[string]string) {
	t.Helper()
	for p, c := range files {
		writeFile(t, filepath.Join(dir, p), c)
	}
	gitIn(t, dir, "add", ".")
	gitIn(t, dir, "-c", "user.name="+name, "-c", "user.email="+email, "commit", "-q", "--author", name+" <"+email+">", "-m", subject)
}

// Requirement: the commit goes to a branch of the writer's own, and the request's title is a single line,
// since it travels as a git push option (merge_request.title), which holds no line break.
func TestRequestNameIsTheWritersOwnBranchAndAOneLineTitle(t *testing.T) {
	now := time.Date(2026, 3, 9, 10, 15, 0, 0, time.UTC)
	dir := writerRepo(t)
	writeAndCommitAs(t, dir, "Carol Reyes", "carol.reyes@example.com", "promote: Sync pauses on metered networks",
		map[string]string{"notes/sync-pauses-on-metered-networks.md": "---\ntitle: Sync pauses on metered networks\n---\nThe client does not upload on a metered network.\n"})
	branch, title, err := requestName(dir, "main", now)
	if err != nil {
		t.Fatal(err)
	}
	if want := "ctx/carol-reyes/20260309-101500-promote-sync-pauses-on-metered-networks"; branch != want {
		t.Errorf("the branch is %q, want %q", branch, want)
	}
	if want := "promote: Sync pauses on metered networks"; title != want {
		t.Errorf("the title is %q, want %q", title, want)
	}

	// A second commit, whose subject holds a tab: the title names the first and counts the rest.
	writeAndCommitAs(t, dir, "Carol Reyes", "carol.reyes@example.com", "promote: Logs keep\t30 days",
		map[string]string{"notes/logs-keep-30-days.md": "---\ntitle: Logs keep 30 days\n---\nSync logs are kept for 30 days.\n"})
	if _, title, _ = requestName(dir, "main", now); title != "promote: Sync pauses on metered networks (and 1 more)" {
		t.Errorf("the title of two commits is %q", title)
	}
	if _, title, _ = requestName(dir, "HEAD~1", now); title != "promote: Logs keep 30 days" {
		t.Errorf("a subject with a tab gives the title %q, want one line with single spaces", title)
	}

	// An author with no usable name is known by the name part of their email.
	writeAndCommitAs(t, dir, "王芳", "wang.fang@example.com", "promote: Queues drain oldest first",
		map[string]string{"notes/queues-drain-oldest-first.md": "---\ntitle: Queues drain oldest first\n---\nA device uploads its oldest queued file first.\n"})
	if branch, _, _ = requestName(dir, "HEAD~1", now); branch != "ctx/wang-fang/20260309-101500-promote-queues-drain-oldest-first" {
		t.Errorf("the branch of an author named in another script is %q", branch)
	}
}

// Requirement: ctx tells the person which of these happened: GitLab opened the merge request with the push, or
// only named where to open one; GitHub named where to open the pull request; any other host named nothing.
func TestTheHostsAnswerToThePushSaysWhatHappened(t *testing.T) {
	const branch = "ctx/carol-reyes/20260309-101500-promote-sync-pauses-on-metered-networks"
	pushed := "To gitlab.example.com:sync/orbit.git\n*\tHEAD:refs/heads/" + branch + "\t[new branch]\nDone\n"
	for name, c := range map[string]struct {
		answer, host, addr string
		open               bool
	}{
		"GitLab opened the merge request the push options asked for": {
			"remote: \nremote: View merge request for " + branch + ":        \nremote:   https://gitlab.example.com/sync/orbit/-/merge_requests/14        \nremote: \n" + pushed,
			"gitlab", "https://gitlab.example.com/sync/orbit/-/merge_requests/14", true},
		"GitLab took the branch and opened nothing": {
			"remote: \nremote: To create a merge request for " + branch + ", visit:        \nremote:   https://gitlab.example.com/sync/orbit/-/merge_requests/new?merge_request%5Bsource_branch%5D=ctx%2Fcarol-reyes%2F20260309-101500-promote-sync-pauses-on-metered-networks        \nremote: \n" + pushed,
			"gitlab", "https://gitlab.example.com/sync/orbit/-/merge_requests/new?merge_request%5Bsource_branch%5D=ctx%2Fcarol-reyes%2F20260309-101500-promote-sync-pauses-on-metered-networks", false},
		"GitHub took the branch": {
			"remote: \nremote: Create a pull request for '" + branch + "' on GitHub by visiting:        \nremote:      https://github.com/acme/orbit/pull/new/" + branch + "        \nremote: \n" + pushed,
			"github", "https://github.com/acme/orbit/pull/new/" + branch, false},
		"a plain git host took the branch": {pushed, "", "", false},
	} {
		if host, addr, open := readPushAnswer(c.answer); host != c.host || addr != c.addr || open != c.open {
			t.Errorf("%s: read as host %q, address %q, open %v", name, host, addr, open)
		}
	}
}

// Requirement: on GitHub, without gh, ctx prints the address that opens the pull request. gh is looked up by
// a name no computer has, so the real one is never run.
func TestWithoutGhTheAddressThatOpensThePullRequestIsPrinted(t *testing.T) {
	url, _ := gitOrigin(t, map[string]string{"HUB.md": orbitHubMD, "timeline.md": "# Timeline\n"})
	syncHome(t, &Hub{Name: "orbit", Git: url, Mode: "editable"})
	h := Hub{Name: "orbit", Git: url, Mode: "editable"}.resolved()
	clone := h.Root()
	os.MkdirAll(filepath.Dir(clone), 0o755)
	gitIn(t, filepath.Dir(clone), "clone", "-q", url, clone)
	gitIn(t, clone, "checkout", "-q", "--detach", "origin/main")
	writeAndCommitAs(t, clone, "Carol Reyes", "carol.reyes@example.com", "promote: Sync pauses on metered networks",
		map[string]string{"notes/sync-pauses-on-metered-networks.md": "---\ntitle: Sync pauses on metered networks\n---\nThe client does not upload on a metered network.\n"})
	sha, _ := gitCmd(clone, "rev-parse", "HEAD")
	gitIn(t, clone, "checkout", "-q", "--detach", "origin/main")
	wt := filepath.Join(t.TempDir(), "wt")
	gitIn(t, clone, "worktree", "add", "-q", "--detach", wt, sha)

	was := ghProgram
	ghProgram = "gh-that-no-computer-has"
	t.Cleanup(func() { ghProgram = was })
	const branch = "ctx/carol-reyes/20260309-101500-promote-sync-pauses-on-metered-networks"
	const address = "https://github.com/acme/orbit/pull/new/" + branch
	lines, err := openRequest(h, requestArgs{Dir: wt, ID: "20260309-101500-411", Branch: branch, Title: "promote: Sync pauses on metered networks", Host: "github",
		Answer: "remote: \nremote: Create a pull request for '" + branch + "' on GitHub by visiting:        \nremote:      " + address + "        \nremote: \n"})
	if err != nil {
		t.Fatal(err)
	}
	want := []string{
		"pushed " + sha[:7] + " to branch " + branch + ", not to main: main is protected on this hub's host",
		"no pull request is open yet (gh is not installed): open it at " + address,
		"ctx status lists it until main holds it",
	}
	if strings.Join(lines, "\n") != strings.Join(want, "\n") {
		t.Fatalf("the person is told:\n%s\nwant:\n%s", strings.Join(lines, "\n"), strings.Join(want, "\n"))
	}
	listed := []string{
		"  " + sha[:7] + " promote: Sync pauses on metered networks",
		"    waits: on branch " + branch + ", with no pull request open yet",
		"    clears: opening the pull request at " + address + ", then its merge",
	}
	if got := strings.Join(waitingText(waitingCommits(h)), "\n"); got != strings.Join(listed, "\n") {
		t.Fatalf("the pending list reads:\n%s\nwant:\n%s", got, strings.Join(listed, "\n"))
	}

	// GitHub names that address only for a branch it has not seen: for one it has, the hub's git address gives it.
	h.Git = "git@github.com:acme/orbit.git"
	lines, err = openRequest(h, requestArgs{Dir: wt, ID: "20260309-102000-562", Branch: branch, Title: "promote: Sync pauses on metered networks", Host: "github",
		Answer: "To github.com:acme/orbit.git\n \tHEAD:refs/heads/" + branch + "\t5a6b7c8..9d0e1f2\nDone\n"})
	if err != nil {
		t.Fatal(err)
	}
	if want[1] != lines[1] {
		t.Errorf("without an address from GitHub the person is told %q, want %q", lines[1], want[1])
	}
}

// Requirement: a note waits in its request until the default branch holds it, however the host merged the
// request; and a request that no longer merges is known as conflicted, as the host reports it.
func TestMergeStateFollowsTheHubsBranch(t *testing.T) {
	dir := writerRepo(t)
	const decision = "decisions/2026-03-09-park-after-3-auth-failures.md"
	const line = "- 2026-03-09 [[2026-03-09-park-after-3-auth-failures]] Park after 3 auth failures\n"
	gitIn(t, dir, "checkout", "-q", "-b", "request", "main")
	writeAndCommitAs(t, dir, "Carol Reyes", "carol.reyes@example.com", "promote: Park after 3 auth failures", map[string]string{
		decision:      "---\ntitle: Park after 3 auth failures\ndate: \"2026-03-09\"\nstatus: active\n---\nAfter 3 failed sign-ins the client parks for 15 minutes.\n",
		"timeline.md": "# Timeline\n" + line})
	other := func(branch, from string) { // another writer's decision reaches the hub: one more timeline line
		gitIn(t, dir, "checkout", "-q", "-b", branch, from)
		timeline, err := os.ReadFile(filepath.Join(dir, "timeline.md"))
		if err != nil {
			t.Fatal(err)
		}
		writeAndCommitAs(t, dir, "Alice Okafor", "alice.okafor@example.com", "promote: Uploads are chunked at 4 MB", map[string]string{
			"decisions/2026-03-09-uploads-are-chunked-at-4-mb.md": "---\ntitle: Uploads are chunked at 4 MB\ndate: \"2026-03-09\"\nstatus: active\n---\nUploads are split into 4 MB chunks.\n",
			"timeline.md": string(timeline) + "- 2026-03-09 [[2026-03-09-uploads-are-chunked-at-4-mb]] Uploads are chunked at 4 MB\n"})
	}

	if got := mergeState(dir, "main", "request"); got != "waits" {
		t.Errorf("before the request merged it reads %q, want waits", got)
	}

	gitIn(t, dir, "checkout", "-q", "-b", "merged", "main")
	gitIn(t, dir, "merge", "-q", "--no-ff", "-m", "Merge branch 'request' into 'main'", "request")
	if got := mergeState(dir, "merged", "request"); got != "held" {
		t.Errorf("after a merge commit it reads %q, want held", got)
	}

	gitIn(t, dir, "checkout", "-q", "-b", "squashed", "main")
	gitIn(t, dir, "merge", "-q", "--squash", "request")
	gitIn(t, dir, "commit", "-q", "-m", "promote: Park after 3 auth failures (!14)")
	if got := mergeState(dir, "squashed", "request"); got != "held" {
		t.Errorf("after a squash merge it reads %q, want held", got)
	}

	// The next decision reaches the hub after the squash, before the writer's next fetch: timeline.md differs from
	// the request's again, and the request still merged.
	other("squashed-then-moved", "squashed")
	if got := mergeState(dir, "squashed-then-moved", "request"); got != "held" {
		t.Errorf("after a squash merge and another decision it reads %q, want held", got)
	}

	other("moved", "main")
	if got := mergeState(dir, "moved", "request"); got != "conflict" {
		t.Errorf("after another decision added its own timeline line it reads %q, want conflict", got)
	}

	gitIn(t, dir, "checkout", "-q", "-b", "elsewhere", "main")
	writeAndCommitAs(t, dir, "Alice Okafor", "alice.okafor@example.com", "promote: Uploads use 4 MB chunks",
		map[string]string{"notes/uploads-use-4-mb-chunks.md": "---\ntitle: Uploads use 4 MB chunks\n---\nUploads are split into 4 MB chunks.\n"})
	if got := mergeState(dir, "elsewhere", "request"); got != "waits" {
		t.Errorf("after a note that touches other files it reads %q, want waits", got)
	}
}

// Requirement: a note waits in its request until the default branch holds it, also when a reviewer changed the
// request's branch. What the branch ends in decides then, and only while it still carries the writer's note: a note
// the hub never took must stay listed.
func TestAReviewedRequestIsOverWhenTheHubHoldsTheReviewedNote(t *testing.T) {
	dir := writerRepo(t)
	const note = "notes/retries-back-off.md"
	const text = "---\ntitle: Retries back off\n---\nA failed upload waits twice as long each time.\n"
	commit := func(subject string, files map[string]string) {
		writeAndCommitAs(t, dir, "Sam Reviewer", "sam.reviewer@example.com", subject, files)
	}
	on := func(branch, from string) { gitIn(t, dir, "checkout", "-q", "-b", branch, from) }
	on("request", "main")
	writeAndCommitAs(t, dir, "Carol Reyes", "carol.reyes@example.com", "promote: Retries back off", map[string]string{note: text})
	on("reviewed", "request")
	commit("review: name the longest wait", map[string]string{note: text + "The longest wait is 10 minutes.\n"})
	squash := func(branch, into, from string) {
		on(branch, into)
		gitIn(t, dir, "merge", "-q", "--squash", from)
		gitIn(t, dir, "commit", "-q", "-m", "promote: Retries back off (!14)")
	}
	expect := func(when, into, head, want string) {
		t.Helper()
		if got := requestState(dir, into, "request", head); got != want {
			t.Errorf("%s: it reads %q, want %q", when, got, want)
		}
	}

	expect("the reviewer edited the note and nobody merged it", "main", "reviewed", "waits")
	squash("squashed", "main", "reviewed")
	expect("the host squashed the reviewed branch", "squashed", "reviewed", "held")

	on("moved", "main")
	commit("promote: Uploads use 4 MB chunks", map[string]string{"notes/uploads-use-4-mb-chunks.md": "---\ntitle: Uploads use 4 MB chunks\n---\nUploads are split into 4 MB chunks.\n"})
	on("rewritten", "reviewed")
	gitIn(t, dir, "rebase", "-q", "moved")
	squash("rewritten-and-squashed", "moved", "rewritten")
	expect("the host rebased the reviewed branch first", "rewritten-and-squashed", "rewritten", "held")

	expect("somebody reset the request's branch to the hub's", "moved", "moved", "waits")
	on("reverted", "request")
	gitIn(t, dir, "revert", "--no-edit", "HEAD")
	expect("somebody reverted the note on the request's branch", "moved", "reverted", "waits")

	// Another writer files the same note, so the request no longer merges until somebody settles it on its branch.
	on("taken", "main")
	commit("promote: Retries back off", map[string]string{note: "---\ntitle: Retries back off\n---\nA failed upload waits a minute.\n"})
	expect("the hub took another writer's note under the same name", "taken", "", "conflict")
	expect("the reviewer edited the note and left the conflict", "taken", "reviewed", "conflict")
	on("resolved", "request")
	gitIn(t, dir, "merge", "-q", "-s", "ours", "--no-commit", "taken")
	commit("Merge branch 'main' into the request", map[string]string{note: text + "The first wait is a minute.\n"})
	expect("the reviewer resolved the conflict on the request's branch", "taken", "resolved", "waits")
	squash("resolved-and-squashed", "taken", "resolved")
	expect("the host squashed the resolved branch", "resolved-and-squashed", "resolved", "held")
}

// Requirement: while ctx looks whether the hub took a request, it holds the hub's lock, and another session's publish
// waits at most 10 seconds for that. A clone ctx manages holds no old versions of the hub's files, so the ones the
// look needs come in one call, however many decisions reached the hub. The host keeps reachability bitmaps, as GitLab
// and GitHub do for a repository after its first housekeeping: a fresh one has none, and answers this call differently.
func TestALookAtARequestAsksTheHubOnce(t *testing.T) {
	url, work := gitOrigin(t, map[string]string{"HUB.md": orbitHubMD, "timeline.md": "# Timeline\n"})
	base := t.TempDir()
	calls, serve, clone := filepath.Join(base, "calls"), filepath.Join(base, "upload-pack"), filepath.Join(base, "orbit")
	gitIn(t, strings.TrimPrefix(url, "file://"), "config", "uploadpack.allowFilter", "true")
	writeFile(t, serve, "#!/bin/sh\necho call >> '"+calls+"'\nexec git-upload-pack \"$@\"\n")
	if err := os.Chmod(serve, 0o755); err != nil {
		t.Fatal(err)
	}
	gitIn(t, base, "clone", "-q", "--filter=blob:none", url, clone)
	gitIn(t, clone, "config", "remote.origin.uploadpack", "'"+serve+"'")
	decide := func(dir, who, title, slug string) {
		timeline, err := os.ReadFile(filepath.Join(dir, "timeline.md"))
		if err != nil {
			t.Fatal(err)
		}
		writeAndCommitAs(t, dir, who, strings.ToLower(who)+"@example.com", "promote: "+title, map[string]string{
			"decisions/2026-03-09-" + slug + ".md": "---\ntitle: " + title + "\ndate: \"2026-03-09\"\nstatus: active\n---\n" + title + ".\n",
			"timeline.md":                          string(timeline) + "- 2026-03-09 [[2026-03-09-" + slug + "]] " + title + "\n"})
	}
	gitIn(t, clone, "checkout", "-q", "-b", "request")
	decide(clone, "Carol", "Park after 3 auth failures", "park-after-3-auth-failures")
	for _, slug := range []string{"uploads-are-chunked", "backoff-is-jittered", "downloads-come-first", "logs-keep-30-days",
		"tokens-rotate-daily", "chunks-are-hashed", "clocks-are-not-trusted", "queues-drain-oldest-first"} {
		decide(work, "Alice", strings.ReplaceAll(slug, "-", " "), slug)
	}
	gitIn(t, work, "push", "-q", "origin", "main")
	gitIn(t, clone, "fetch", "-q", "origin", "main")
	gitIn(t, strings.TrimPrefix(url, "file://"), "repack", "-adbq")
	if err := os.WriteFile(calls, nil, 0o644); err != nil {
		t.Fatal(err)
	}
	if got := mergeState(clone, "origin/main", "request"); got != "conflict" {
		t.Errorf("after 8 decisions by others it reads %q, want conflict", got)
	}
	asked, err := os.ReadFile(calls)
	if err != nil {
		t.Fatal(err)
	}
	if n := strings.Count(string(asked), "call"); n != 1 {
		t.Errorf("the hub was asked %d times for the versions of 8 commits, want once", n)
	}
}

// Requirement: ctx learns from the host what a request ends in when somebody else changed it. The writer's branch says
// so while it is there. Once it is gone, the ref GitLab and GitHub each keep for the request does: that ref follows
// a push only after a moment, so it does not count beside the branch. When neither names somebody else's commit, ctx
// learns that the branch it saw changed is gone.
func TestTheHostIsAskedWhatARequestEndsIn(t *testing.T) {
	url, work := gitOrigin(t, map[string]string{"HUB.md": orbitHubMD, "timeline.md": "# Timeline\n"})
	syncHome(t, &Hub{Name: "orbit", Git: url, Mode: "editable"})
	h := Hub{Name: "orbit", Git: url, Mode: "editable"}.resolved()
	os.MkdirAll(filepath.Dir(h.Root()), 0o755)
	gitIn(t, filepath.Dir(h.Root()), "clone", "-q", url, h.Root())
	head := func(title string, refs ...string) string { // a commit on the host that is not in ctx's clone
		gitIn(t, work, "checkout", "-q", "--detach", "main")
		writeAndCommitAs(t, work, "Sam Reviewer", "sam.reviewer@example.com", "review: "+title, map[string]string{"notes/review.md": "---\ntitle: " + title + "\n---\n"})
		for _, ref := range refs {
			gitIn(t, work, "push", "-q", "origin", "HEAD:"+ref)
		}
		sha, _ := gitCmd(work, "rev-parse", "HEAD")
		return sha
	}
	const gitlab, github = "https://gitlab.example.com/sync/orbit/-/merge_requests/", "https://github.com/acme/orbit/pull/"
	w := loadWaits("orbit")
	merged := head("Retries back off", "refs/merge-requests/14/head")
	w.Requests["merged on GitLab"] = requestRecord{Host: "gitlab", Branch: "ctx/carol/1", URL: gitlab + "14", Open: true, Tip: "0fe1d2c"}
	pulled := head("Queues drain oldest first", "refs/pull/7/head")
	w.Requests["merged on GitHub"] = requestRecord{Host: "github", Branch: "ctx/carol/2", URL: github + "7", Open: true, Tip: "3c4b5a6"}
	before := head("Logs keep 30 days", "refs/merge-requests/15/head")
	pushed := head("Logs keep 30 days, then go", "refs/heads/ctx/carol/3")
	w.Requests["as ctx just pushed it"] = requestRecord{Host: "gitlab", Branch: "ctx/carol/3", URL: gitlab + "15", Open: true, Tip: pushed}
	reviewed := head("Tokens rotate daily", "refs/heads/ctx/carol/4")
	w.Requests["changed, with no request ctx knows of"] = requestRecord{Host: "github", Branch: "ctx/carol/4", URL: "https://github.com/acme/orbit/pull/new/ctx/carol/4", Tip: "5a6b7c8"}
	gone := head("Chunks are hashed", "refs/pull/8/head")
	w.Requests["merged as ctx pushed it"] = requestRecord{Host: "github", Branch: "ctx/carol/5", URL: github + "8", Open: true, Tip: gone}
	w.Requests["changed once, then gone"] = requestRecord{Branch: "ctx/carol/6", Tip: "6b7c8d9", Head: "7c8d9e0"}
	putBack := head("Gateways share no state", "refs/pull/9/head")
	w.Requests["changed once, put back, then gone"] = requestRecord{Host: "github", Branch: "ctx/carol/7", URL: github + "9", Open: true, Tip: putBack, Head: "8d9e0f1"}
	if err := saveWaits("orbit", w); err != nil {
		t.Fatal(err)
	}
	want := map[string]string{"merged on GitLab": merged, "merged on GitHub": pulled, "as ctx just pushed it": "", "changed, with no request ctx knows of": reviewed,
		"changed once, then gone": "gone", "changed once, put back, then gone": "gone"}
	if heads := fetchRequestHeads(h); !maps.Equal(heads, want) {
		t.Fatalf("the requests end in %v; want %v", heads, want)
	}
	for sha, fetched := range map[string]bool{merged: true, pulled: true, reviewed: true, before: false, gone: false} {
		if _, err := gitCmd(h.Root(), "cat-file", "-e", sha+"^{commit}"); (err == nil) != fetched {
			t.Errorf("commit %s is in ctx's clone: %v, want %v", sha, err == nil, fetched)
		}
	}
}

// Requirement: HUB.md says how a confirmed note reaches the hub's branch. It is push unless it says request.
func TestHubSpecPublishIsPushUnlessItSaysRequest(t *testing.T) {
	said := func(line string) string {
		return strings.Replace(orbitHubMD, "links: wikilink\n", "links: wikilink\n"+line, 1)
	}
	if spec, err := parseHubSpec(orbitHubMD); err != nil || spec.Publish != "push" {
		t.Errorf("a HUB.md that says nothing does not publish by push: %+v (%v)", spec, err)
	}
	if spec, err := parseHubSpec(said("publish: request\n")); err != nil || spec.Publish != "request" {
		t.Errorf("publish: request is not read as request: %+v (%v)", spec, err)
	}
	if _, err := parseHubSpec(said("publish: review\n")); err == nil || !strings.Contains(err.Error(), "publish must be push or request") {
		t.Errorf("publish: review was taken: %v", err)
	}
}

// Requirement: any value but push and request stops the push, and a mistake in another line of HUB.md does not switch
// the rule off (README, Hubs that take requests).
func TestTheRuleHoldsWhenAnotherLineOfHubMDIsWrong(t *testing.T) {
	said := func(lines string) string {
		return strings.Replace(orbitHubMD, "links: wikilink\n", "links: wikilink\n"+lines, 1)
	}
	for name, c := range map[string]struct{ text, rule string }{
		"a duration ctx cannot read":               {said("publish: request\nstale_after: { note: soon }\n"), "request"},
		"a line that is not YAML":                  {said("publish: request # everyone reviews\ndescription: Orbit: sync epic\n"), "request"},
		"frontmatter that is never closed":         {"---\nhub: orbit\npublish: \"request\"\n\n# Orbit sync\n", "request"},
		"Windows line ends":                        {strings.ReplaceAll(said("publish: request\n"), "\n", "\r\n"), "request"},
		"a line that is not YAML and no rule":      {said("description: Orbit: sync epic\n"), "push"},
		"no frontmatter and no rule":               {"# Orbit sync\n\nNotes for the Orbit sync epic.\n", "push"},
		"a rule ctx does not know, among the rest": {said("publish: review\nstale_after: { note: soon }\n"), ""},
		"two rules that disagree":                  {said("publish: push\npublish: request\n"), ""},
		"a list":                                   {said("publish:\n  - request\n"), ""},
		"a map":                                    {said("publish:\n  mode: request\n"), ""},
		"no value":                                 {said("publish:\n"), ""},
		"the rule on the next line":                {said("publish:\n  request\n"), "request"},
		"the rule on the next line, among a line that is not YAML": {said("publish:\n  request\ndescription: Orbit: sync epic\n"), ""},
	} {
		rule, err := publishIn(c.text)
		if rule != c.rule || (err == nil) != (c.rule != "") {
			t.Errorf("%s: the rule reads %q (%v), want %q", name, rule, err, c.rule)
		}
	}
}
