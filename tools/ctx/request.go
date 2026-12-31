package main

import (
	"context"
	"errors"
	"fmt"
	"net/url"
	"os"
	"os/exec"
	"regexp"
	"slices"
	"strings"
	"time"
	"unicode"
)

// publishRule is how a confirmed note reaches h's branch, as its HUB.md says: push or request. A clone ctx
// manages answers from the hub's branch as last fetched, which bin/ctx-promote fetches before it asks: the
// clone's own files move only at the next sync.
func publishRule(h Hub) (string, error) {
	text := ""
	if h.Git != "" && h.Path == "" && h.Format != "local" && h.Format != "draft" {
		text, _ = gitText(h.Root(), "show", "origin/"+h.Branch+":HUB.md")
	}
	if text == "" {
		b, _ := os.ReadFile(hubSpecPath(h))
		text = string(b)
	}
	return publishIn(text)
}

// A confirmed note reaches some hubs through a request instead of a push: the hub's HUB.md says publish:
// request, or its host refuses a push to the hub's branch as protected. bin/ctx-promote then pushes the commits
// to a branch of the writer's own. This file names that branch, reads what the host answered, opens the request
// where the host needs a second step, and keeps what waits in a request until the hub's branch holds it: under
// refs/ctx/request/<hub>/<id> in a clone ctx manages, and as the checkout's own unpushed commits otherwise.

// requestRecord is one request of this writer on a hub.
type requestRecord struct {
	Branch     string `json:"branch"`               // the writer's branch on the host
	Tip        string `json:"tip"`                  // the commit that branch holds, as ctx last pushed it
	Head       string `json:"head,omitempty"`       // the last commit ctx saw there that somebody else put on it
	Target     string `json:"target"`               // the hub's branch the request merges into
	Host       string `json:"host,omitempty"`       // gitlab | github; "" for any other host
	URL        string `json:"url,omitempty"`        // the request's address when Open, else the address that opens one
	Open       bool   `json:"open,omitempty"`       // the host holds a request; false while only the branch exists
	Conflicted bool   `json:"conflicted,omitempty"` // at the last fetch the branch no longer merged into Target
	Changed    bool   `json:"changed,omitempty"`    // the host's branch is not as ctx left it, so ctx did not replace it
	Merged     bool   `json:"merged,omitempty"`     // a checkout of the person's own: Target holds these commits' changes
}

// heldThere says that the branch on the host ends in somebody else's commit, so ctx neither replays nor asks about its
// own. Changed alone does not say so: a push also marks a branch that has gone, or one an older git cannot compare,
// and there only a replay shows what is left.
func (r requestRecord) heldThere() bool { return r.Head != "" && r.Changed }

// ownRequest is the id of the one request a checkout of the person's own has: its unpushed commits ride together.
const ownRequest = "own"

func requestRefs(hub string) string { return "refs/ctx/request/" + hub + "/" }

var (
	gitlabProtectedRe = regexp.MustCompile(`(?i)not allowed to push code to protected branches`)
	githubProtectedRe = regexp.MustCompile(`\bGH0(06|13)\b`)
	// Gitea and Forgejo say "Not allowed to push to protected branch main".
	otherProtectedRe = regexp.MustCompile(`(?i)protected branch`)
)

// protectedRefusal reads the words a host gave when it refused a push. ok when they say the branch is protected,
// so the commit can still reach the hub through a request; host is gitlab, github, or "" for another host. The
// words decide, never the address: a GitLab or a GitHub of a company's own answers under any name.
func protectedRefusal(words string) (host string, ok bool) {
	switch {
	case gitlabProtectedRe.MatchString(words):
		return "gitlab", true
	case githubProtectedRe.MatchString(words):
		return "github", true
	case otherProtectedRe.MatchString(words):
		return "", true
	}
	return "", false
}

// oneLine makes s fit a git push option, which holds no line break: every run of white space and control
// characters becomes one space. It is cut to max runes.
func oneLine(s string, max int) string {
	s = strings.Join(strings.FieldsFunc(s, func(r rune) bool { return unicode.IsSpace(r) || unicode.IsControl(r) }), " ")
	if r := []rune(s); len(r) > max {
		s = strings.TrimSpace(string(r[:max]))
	}
	return s
}

var notSlugRe = regexp.MustCompile(`[^a-z0-9]+`)

// slug is s as a part of a branch name: lower-case letters and digits joined by dashes, at most max characters.
func slug(s string, max int) string {
	s = strings.Trim(notSlugRe.ReplaceAllString(strings.ToLower(s), "-"), "-")
	if len(s) > max {
		s = strings.Trim(s[:max], "-")
	}
	return s
}

// requestName names the branch and the title of a request for the commits dir holds on top of base. The branch
// is the writer's own: ctx/<who>/<time>-<title>, with who from the name, or failing that the email, of the
// newest commit's author.
func requestName(dir, base string, now time.Time) (branch, title string, err error) {
	subjects, err := gitCmd(dir, "log", "--reverse", "--format=%s", base+"..HEAD")
	if err != nil {
		return "", "", fmt.Errorf("git log %s..HEAD in %s: %s", base, dir, subjects)
	}
	if subjects == "" {
		return "", "", fmt.Errorf("%s holds no commit on top of %s", dir, base)
	}
	list := strings.Split(subjects, "\n")
	title = list[0]
	if len(list) > 1 {
		title += fmt.Sprintf(" (and %d more)", len(list)-1)
	}
	if title = oneLine(title, 200); title == "" {
		title = "ctx: shared notes"
	}
	author, _ := gitCmd(dir, "log", "-1", "--format=%an%x09%ae", "HEAD")
	name, email, _ := strings.Cut(author, "\t")
	who := slug(name, 24)
	if who == "" {
		local, _, _ := strings.Cut(email, "@")
		who = slug(local, 24)
	}
	if who == "" {
		who = "writer"
	}
	branch = "ctx/" + who + "/" + now.Format("20060102-150405")
	if s := slug(title, 40); s != "" {
		branch += "-" + s
	}
	return branch, title, nil
}

var (
	mergeRequestRe    = regexp.MustCompile(`https?://\S+/-/merge_requests/\d+`)
	newMergeRequestRe = regexp.MustCompile(`https?://\S+/-/merge_requests/new\S*`)
	newPullRe         = regexp.MustCompile(`https?://\S+/pull/new/\S+`)
	pullRe            = regexp.MustCompile(`https?://\S+/pull/\d+`)
)

// readPushAnswer reads what a host printed when it took a push of a new branch. GitLab names the merge request
// its push options opened, or the address that opens one; GitHub names the address that opens a pull request.
// host is "" when the answer names neither, as a plain git host's does.
func readPushAnswer(out string) (host, addr string, open bool) {
	var remote []string
	for _, l := range strings.Split(out, "\n") {
		if rest, ok := strings.CutPrefix(strings.TrimSpace(l), "remote:"); ok {
			remote = append(remote, rest)
		}
	}
	said := strings.Join(remote, "\n")
	if m := mergeRequestRe.FindString(said); m != "" {
		return "gitlab", m, true
	}
	if m := newMergeRequestRe.FindString(said); m != "" {
		return "gitlab", m, false
	}
	if m := newPullRe.FindString(said); m != "" {
		return "github", m, false
	}
	return "", "", false
}

// newPullAddress is the address that opens a pull request for branch on the GitHub the git address names, for a
// push GitHub answered without one; "" for an address that names no host.
func newPullAddress(gitAddr, branch string) string {
	host, path := splitGitAddress(gitAddr)
	if host == "" {
		return ""
	}
	return "https://" + host + "/" + strings.Trim(strings.TrimSuffix(strings.TrimRight(path, "/"), ".git"), "/") + "/pull/new/" + branch
}

// ghRepo is the repository as gh takes it, from the address that opens a pull request: OWNER/REPO, with the
// host in front when it is not github.com.
func ghRepo(newPull string) string {
	u, err := url.Parse(newPull)
	if err != nil {
		return ""
	}
	path, _, ok := strings.Cut(strings.Trim(u.Path, "/"), "/pull/new/")
	if !ok || strings.Count(path, "/") != 1 {
		return ""
	}
	if u.Hostname() == "github.com" {
		return path
	}
	return u.Hostname() + "/" + path
}

// ghProgram is GitHub's own command line program, looked up on the PATH; tests name a stand-in.
var ghProgram = "gh"

// openPull opens a pull request with gh, which signs in on its own, and returns its address. gh also names the
// pull request a branch already has, and that address serves as well.
func openPull(program, repo, base, branch, title, body string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), gitTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, program, "pr", "create", "--repo", repo, "--base", base, "--head", branch, "--title", title, "--body", body)
	cmd.Env = append(os.Environ(), "GH_PROMPT_DISABLED=1", "NO_COLOR=1")
	out, err := cmd.CombinedOutput()
	if m := pullRe.FindString(string(out)); m != "" {
		return m, nil
	}
	if err == nil {
		err = errors.New("gh named no pull request")
	}
	if first, _, _ := strings.Cut(strings.TrimSpace(string(out)), "\n"); first != "" {
		err = errors.New(oneLine(first, 200))
	}
	return "", err
}

// requestKind is what the host calls a request.
func requestKind(host string) string {
	switch host {
	case "gitlab":
		return "merge request"
	case "github":
		return "pull request"
	}
	return "request"
}

// requestArgs is what bin/ctx-promote hands a request step.
type requestArgs struct {
	Dir    string   // the checkout whose HEAD holds the request's commits
	ID     string   // the request; ownRequest in a checkout of the person's own
	Branch string   // the writer's branch the commits were pushed to
	Title  string   // one line, for a pull request gh opens
	Answer string   // what the host printed for the push
	Host   string   // the host its refusal of the hub's branch named: gitlab, github or ""
	Why    string   // rule when HUB.md says publish: request, learned for learned notes, else the host protects the branch
	Took   []string // pending refs whose commits the request now holds
}

// openRequest records the request for the commits a.Dir holds, which bin/ctx-promote just pushed to a.Branch,
// and opens it where the push alone did not: on GitHub with gh, when gh is installed. The lines returned tell
// the person what happened. The ref is written before the record, so a commit is never held by neither.
func openRequest(h Hub, a requestArgs) ([]string, error) {
	tip, err := gitCmd(a.Dir, "rev-parse", "HEAD")
	if err != nil {
		return nil, fmt.Errorf("git rev-parse HEAD in %s: %s", a.Dir, tip)
	}
	if h.Path == "" {
		if out, err := gitCmd(a.Dir, "update-ref", requestRefs(h.Name)+a.ID, tip); err != nil {
			return nil, fmt.Errorf("git update-ref: %s", out)
		}
	}
	w := loadWaits(h.Name)
	rec := w.Requests[a.ID]
	if rec.Branch != a.Branch {
		rec = requestRecord{Branch: a.Branch, Target: h.Branch}
	}
	was := rec
	host, addr, open := readPushAnswer(a.Answer)
	switch {
	case host != "":
		rec.Host = host
	case rec.Host == "":
		rec.Host = a.Host
	}
	if open || (addr != "" && !rec.Open) {
		rec.URL, rec.Open = addr, open
	}
	rec.Tip, rec.Head, rec.Conflicted, rec.Changed, rec.Merged = tip, "", false, false, false
	gh := ""
	if rec.Host == "github" && !rec.Open {
		if rec.URL == "" {
			rec.URL = newPullAddress(h.Git, a.Branch)
		}
		if program, err := exec.LookPath(ghProgram); err != nil {
			gh = "gh is not installed"
		} else if repo := ghRepo(rec.URL); repo == "" {
			gh = "gh was not run: the address names no repository"
		} else if addr, err := openPull(program, repo, h.Branch, a.Branch, a.Title, requestBody(a.Dir, "origin/"+h.Branch)); err != nil {
			gh = "gh could not open it: " + err.Error()
		} else {
			rec.URL, rec.Open = addr, true
		}
	}
	w.Requests[a.ID] = rec
	if err := saveWaits(h.Name, w); err != nil {
		return nil, err
	}
	if h.Path == "" {
		for _, ref := range a.Took {
			if strings.HasPrefix(ref, "refs/ctx/pending/"+h.Name+"/") {
				gitCmd(a.Dir, "update-ref", "-d", ref)
			}
		}
	}
	reason := h.Branch + " is protected on this hub's host"
	switch a.Why {
	case "rule":
		reason = "this hub's HUB.md says publish: request"
	case "learned":
		reason = "its notes were learned from merged requests, and on a hub that others write to one of them merges those"
	}
	kind := requestKind(rec.Host)
	lines := []string{fmt.Sprintf("pushed %s to branch %s, not to %s: %s", tip[:7], a.Branch, h.Branch, reason)}
	switch {
	case rec.Open && was.Open && was.URL == rec.URL:
		lines = append(lines, kind+" "+rec.URL+" holds it now")
	case rec.Open:
		lines = append(lines, "opened "+kind+" "+rec.URL)
	case rec.URL != "" && gh != "":
		lines = append(lines, "no "+kind+" is open yet ("+gh+"): open it at "+rec.URL)
	case rec.URL != "":
		lines = append(lines, "no "+kind+" is open yet: open it at "+rec.URL)
	default:
		lines = append(lines, "no request is open yet: open one for that branch on the hub's host")
	}
	if learned(a.Dir, "origin/"+h.Branch) {
		lines = append(lines, "its reviewer checks three things: the evidence, no secrets, and a clear \"when it applies\"")
	}
	return append(lines, "ctx status lists it until "+h.Branch+" holds it"), nil
}

// requestBody is the text of a pull request gh opens: one line per commit, and what its reviewer checks when the
// commits hold learned notes.
func requestBody(dir, base string) string {
	subjects, _ := gitCmd(dir, "log", "--reverse", "--format=- %s", base+"..HEAD")
	body := "Shared with ctx.\n\n" + subjects
	if learned(dir, base) {
		body += "\n\n" + learnedLead + "\n"
		for i, c := range learnedChecks {
			body += fmt.Sprintf("\n%d. %s", i+1, c)
		}
	}
	return body
}

// learnedTrailer marks a commit whose notes a learning run proposed from merged requests. Nobody who wrote those
// requests has read the notes, so the request that carries them tells its reviewer what to look at.
const learnedTrailer = "Learned-From: merged requests"

const learnedLead = "These notes were learned from merged requests, and someone other than their author merges them. Before merging, check three things:"

var learnedChecks = []string{
	"The evidence: each note links the merged requests it came from. Open them and see that they show what the note says.",
	"No secrets: no key, token, password, customer name or private address in any note.",
	"A clear \"when it applies\": each note says when to use it and when not, and its paths match that.",
}

// learned reports that a commit dir holds on top of base carries the learned trailer.
func learned(dir, base string) bool {
	bodies, _ := gitCmd(dir, "log", "--format=%B", base+"..HEAD")
	for _, l := range strings.Split(bodies, "\n") {
		if strings.TrimSpace(l) == learnedTrailer {
			return true
		}
	}
	return false
}

// othersWrite reports that the hub's branch holds a commit by someone other than dir's own git identity. When
// git cannot say, the answer is yes: learned notes then wait for a reader instead of reaching the hub unread.
func othersWrite(dir, base string) bool {
	// git var names the identity a commit here would get, from the environment or the configuration.
	me, _ := gitCmd(dir, "var", "GIT_AUTHOR_IDENT")
	if i, j := strings.LastIndex(me, "<"), strings.LastIndex(me, ">"); i >= 0 && j > i {
		me = me[i+1 : j]
	}
	authors, _ := gitCmd(dir, "log", "--format=%ae", base)
	for _, a := range strings.Split(authors, "\n") {
		if a = strings.TrimSpace(a); a != "" && !strings.EqualFold(a, me) {
			return true
		}
	}
	return false
}

// requestNote is the same ask on one line, for a host that takes a request's text as a git push option. It is
// empty when no commit holds learned notes.
func requestNote(dir, base string) string {
	if !learned(dir, base) {
		return ""
	}
	parts := make([]string, len(learnedChecks))
	for i, c := range learnedChecks {
		parts[i] = fmt.Sprintf("(%d) %s", i+1, c)
	}
	return learnedLead + " " + strings.Join(parts, " ")
}

// gitExit runs git like gitCmd and also gives its exit status; -1 when git did not run to an end.
func gitExit(dir string, args ...string) (string, int) {
	out, err := gitCmd(dir, args...)
	if err == nil {
		return out, 0
	}
	var ee *exec.ExitError
	if errors.As(err, &ee) {
		return out, ee.ExitCode()
	}
	return out, -1
}

// mergeState says where tip's commits stand against into, the hub's branch as last fetched: held when the branch
// holds what they change, or held it at any point since they left it; conflict when they no longer merge into it,
// which is what a host shows on the request; waits otherwise. The branch holds a merge of them by its history, and
// a squash or a rebase on the host by its content. A later edit of the same note, or the next writer's line in the
// same timeline, changes that content again, so the commits on the way there are asked as well as the newest one.
// It is unknown when git cannot tell: git merge-tree --write-tree needs git 2.38, and the files' versions need the
// hub. An older git still reads a branch that contains tip as held, and bin/ctx-promote push, which replays the
// commits, finds the rest.
func mergeState(dir, into, tip string) string {
	if _, code := gitExit(dir, "merge-base", "--is-ancestor", tip, into); code == 0 {
		return "held"
	}
	base, err := gitCmd(dir, "merge-base", into, tip)
	if err != nil {
		return "waits"
	}
	list, err := gitText(dir, "diff", "--name-only", "--no-renames", "-z", base, tip)
	paths := strings.FieldsFunc(list, func(r rune) bool { return r == 0 })
	if err != nil || len(paths) == 0 {
		return "waits" // commits that change nothing in sum: every branch would read as holding them
	}
	// The bound keeps a sync quick when a request waits while hundreds of commits touch the same timeline.
	walk := func(cmd string, flags ...string) []string {
		return append(append([]string{"--literal-pathspecs", cmd, "--max-count=200"}, flags...), paths...)
	}
	// A clone ctx manages holds no old versions of the hub's files, and git fetches each one it misses in a call of
	// its own. Fetched together here, the commits below cost the hub one call while the caller holds the hub's lock.
	objects, _ := gitCmd(dir, walk("rev-list", "--objects", "--missing=print", into, tip, "^"+base, "--")...)
	var missing []string
	for _, l := range strings.Split(objects, "\n") {
		if sha, ok := strings.CutPrefix(l, "?"); ok {
			missing = append(missing, sha)
		}
	}
	if len(missing) > 0 {
		// With noop, as in git's own fetch of a missing file, git does not name the commits it has. A host that keeps
		// reachability bitmaps would take the clone to hold every file of those, leave out the ones asked for, and the
		// fetch would fail.
		ask := []string{"-c", "fetch.negotiationAlgorithm=noop", "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "origin"}
		if _, err := gitCmd(dir, append(ask, missing...)...); err != nil {
			return "unknown"
		}
	}
	state := "waits"
	if _, code := gitExit(dir, "merge-tree", "--write-tree", into, tip); code == 1 {
		state = "conflict"
	} else if code != 0 {
		return "unknown"
	}
	on, err := gitCmd(dir, walk("log", "--format=%H %T", base+".."+into, "--")...)
	if err != nil {
		return state
	}
	for _, l := range strings.Split(on, "\n") {
		commit, tree, ok := strings.Cut(l, " ")
		if !ok {
			continue
		}
		out, code := gitExit(dir, "merge-tree", "--write-tree", commit, tip)
		if merged, _, _ := strings.Cut(out, "\n"); code == 0 && merged == tree {
			return "held"
		}
	}
	return state
}

var requestNumberRe = regexp.MustCompile(`/(?:-/(merge_requests)|(pull))/(\d+)$`)

// requestHeadRef is the ref under which the host keeps the commit an open request ends in, whoever pushed it: also
// after the request merged and its branch is gone, on GitLab for 14 days. "" when addr is no request's address.
func requestHeadRef(addr string) string {
	m := requestNumberRe.FindStringSubmatch(addr)
	switch {
	case m == nil:
		return ""
	case m[1] != "":
		return "refs/merge-requests/" + m[3] + "/head"
	}
	return "refs/pull/" + m[3] + "/head"
}

// changedThenGone stands for a commit in what fetchRequestHeads returns: the host no longer has a branch that ctx saw
// changed, and names no other commit for its request.
const changedThenGone = "gone"

// fetchRequestHeads asks the host, once for all of h's requests, for the commit each ends in, and fetches the ones
// ctx did not push itself: somebody added to the writer's branch or rewrote it. It returns them by request id, with
// "" for a branch that is as ctx left it and changedThenGone for one that went after such a change, and leaves out a
// request the host says nothing new about. The branch is asked first, because a host moves the request's own ref
// only a moment after a push; that ref answers once the branch is gone.
func fetchRequestHeads(h Hub) map[string]string {
	recs := loadWaits(h.Name).Requests
	if len(recs) == 0 {
		return nil
	}
	args := []string{"ls-remote", "origin"}
	for _, rec := range recs {
		args = append(args, "refs/heads/"+rec.Branch)
		if ref := requestHeadRef(rec.URL); rec.Open && ref != "" {
			args = append(args, ref)
		}
	}
	out, err := gitCmd(h.Root(), args...)
	if err != nil {
		return nil
	}
	at := map[string]string{}
	for _, l := range strings.Split(out, "\n") {
		if sha, ref, ok := strings.Cut(l, "\t"); ok {
			at[ref] = sha
		}
	}
	heads := map[string]string{}
	for id, rec := range recs {
		ref := "refs/heads/" + rec.Branch
		if at[ref] == rec.Tip {
			heads[id] = ""
			continue
		}
		if at[ref] == "" && rec.Open {
			ref = requestHeadRef(rec.URL)
		}
		if at[ref] == "" || at[ref] == rec.Tip {
			if rec.Head != "" {
				heads[id] = changedThenGone
			}
			continue
		}
		if _, err := gitCmd(h.Root(), "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "origin", ref); err == nil {
			heads[id] = at[ref]
		}
	}
	return heads
}

// requestState is mergeState for a request whose commits end in tip as ctx pushed them, and in head on the host
// when somebody else changed its branch ("" when nobody did). The host merges head: a reviewer who edits the note
// there makes the hub's branch hold their text, never the writer's, and one who resolves a conflict there leaves
// nothing for the writer to do. head counts only while it still carries the writer's commits, as they are or
// rebased: a branch reset to the hub's own says nothing about the note, which then keeps waiting.
func requestState(dir, into, tip, head string) string {
	state := mergeState(dir, into, tip)
	if state == "held" || head == "" {
		return state
	}
	base, err := gitCmd(dir, "merge-base", into, tip)
	if err != nil {
		return state
	}
	stamps := func(end string) []string { // a rebase and an amend keep a commit's author and the author's time
		out, err := gitCmd(dir, "log", "--format=%ae %at", base+".."+end)
		if err != nil || out == "" {
			return nil
		}
		return strings.Split(out, "\n")
	}
	mine, theirs := stamps(tip), stamps(head)
	for _, s := range mine {
		if !slices.Contains(theirs, s) {
			return state
		}
	}
	if len(mine) == 0 {
		return state
	}
	return mergeState(dir, into, head)
}

// follow brings r, whose id in heads is id, in line with into, the hub's branch as last fetched, and with what
// fetchRequestHeads found on the host, and returns where its commits stand. What it saw of the host stays in the
// record for the callers that do not ask it. Where git cannot tell, the record stays as the last look left it. The
// commit last seen on a branch that has gone can still show that the request merged. When it does not, because the
// branch changed once more first, the writer's own commits count again: they are what the next push replays.
func (r *requestRecord) follow(dir, into, id string, heads map[string]string) string {
	head, asked := heads[id]
	switch {
	case head == changedThenGone:
		head, asked, r.Changed = r.Head, false, false
	case !asked:
		head = r.Head
	case head == r.Tip:
		head = "" // another session pushed it between the look at the host and this lock
	}
	state := requestState(dir, into, r.Tip, head)
	if head != "" && !asked && !r.Changed && state != "held" {
		state = mergeState(dir, into, r.Tip)
	}
	if state == "unknown" {
		return state
	}
	r.Conflicted = state == "conflict"
	if asked {
		r.Head, r.Changed = head, head != ""
	}
	return state
}

// ownAhead is the range of commits a checkout of the person's own holds for its hub: on the hub's branch there and
// not on the host's. It names the branch, not HEAD or its upstream, because the person may have another branch
// checked out while ctx reads this, and ctx only ever pushes this one.
func ownAhead(h Hub) string {
	if neverPushed(h) {
		return "refs/heads/" + h.Branch
	}
	return "origin/" + h.Branch + "..refs/heads/" + h.Branch
}

// neverPushed says that h's folder knows no host yet, as one ctx hub new made before its first push. Any branch of
// any remote counts as known: a checkout whose remote has another name must not list its whole history as waiting.
func neverPushed(h Hub) bool {
	refs, err := gitCmd(h.Root(), "for-each-ref", "--count=1", "refs/remotes/")
	return err == nil && refs == ""
}

// sweepRequests brings h's requests in line with the hub's branch as last fetched, and with heads, what
// fetchRequestHeads found on the host; nil when the caller did not ask it. A request whose commits the branch
// holds is over: its ref and its record go, and the lines returned say so. The rest are marked when they no longer
// merge. A request ref with no record becomes a pending ref, so its commit is pushed again and never lost. The
// caller holds the hub's lock.
func sweepRequests(h Hub, heads map[string]string) ([]string, error) {
	root, into := h.Root(), "origin/"+h.Branch
	w := loadWaits(h.Name)
	if h.Path != "" {
		rec, ok := w.Requests[ownRequest]
		if !ok {
			return nil, nil
		}
		ahead, err := gitCmd(root, "rev-list", ownAhead(h))
		if err != nil {
			return nil, nil // no local copy of the hub's branch to compare: the record stays as it is
		}
		state := rec.follow(root, into, ownRequest, heads)
		// Once merged, a request stays merged until the next push of its branch: a later sweep may not ask the host.
		rec.Merged = rec.Merged || state == "held"
		rec.Conflicted = rec.Conflicted && !rec.Merged
		// The checkout still holds the request's commits while one of them is ahead of the host's branch. After the
		// person's own rebase none is: a request the branch holds is then over, and any other stays for their
		// next push to update.
		in, _ := gitCmd(root, "rev-list", into+".."+rec.Tip)
		mine := strings.Fields(ahead)
		still := slices.ContainsFunc(strings.Fields(in), func(c string) bool { return slices.Contains(mine, c) })
		if len(mine) == 0 || (rec.Merged && !still) {
			delete(w.Requests, ownRequest)
		} else {
			w.Requests[ownRequest] = rec
		}
		return nil, saveWaits(h.Name, w)
	}
	refs, err := gitCmd(root, "for-each-ref", "--format=%(refname) %(objectname)", requestRefs(h.Name))
	if err != nil {
		return nil, fmt.Errorf("git for-each-ref in %s: %s", root, refs)
	}
	if refs == "" && len(w.Requests) == 0 {
		return nil, nil
	}
	var over []string
	live := map[string]bool{}
	for _, l := range strings.Split(refs, "\n") {
		ref, tip, ok := strings.Cut(l, " ")
		if !ok {
			continue
		}
		id := strings.TrimPrefix(ref, requestRefs(h.Name))
		rec, known := w.Requests[id]
		rec.Tip = tip
		switch state := rec.follow(root, into, id, heads); {
		case state == "held":
			if known {
				over = append(over, rec.over())
			}
			dropRequest(h, w, id)
		case !known:
			gitCmd(root, "update-ref", "refs/ctx/pending/"+h.Name+"/"+id, tip)
			gitCmd(root, "update-ref", "-d", ref)
		default:
			w.Requests[id] = rec
			live[id] = true
		}
	}
	for id := range w.Requests {
		if !live[id] {
			delete(w.Requests, id)
		}
	}
	return over, saveWaits(h.Name, w)
}

// named is what a message calls the request: its address, or the branch while no request is open for it.
func (r requestRecord) named() string {
	if r.Open {
		return requestKind(r.Host) + " " + r.URL
	}
	return "branch " + r.Branch
}

// over is the line that tells the person their request is done.
func (r requestRecord) over() string {
	return "nothing of " + r.named() + " is left to merge: " + r.Target + " already holds its changes"
}

// dropRequest forgets a request of a clone ctx manages: its ref, its record, and the clone's copy of the
// writer's branch, which no fetch of the hub's branch would ever remove.
func dropRequest(h Hub, w waits, id string) {
	root := h.Root()
	gitCmd(root, "update-ref", "-d", requestRefs(h.Name)+id)
	if rec, ok := w.Requests[id]; ok {
		gitCmd(root, "update-ref", "-d", "refs/remotes/origin/"+rec.Branch)
		delete(w.Requests, id)
	}
}

// requestWait is why a commit in a request waits and what clears it.
func requestWait(h Hub, rec requestRecord) (reason, why, clears string) {
	kind, where, push := requestKind(rec.Host), rec.named(), pushCommand(h)
	switch {
	case rec.Merged:
		return "request-merged", rec.Target + " holds it since its request merged, and your checkout still holds its own copy",
			"git pull --rebase in " + h.Root()
	case rec.Conflicted && rec.Changed:
		return "request-conflict", where + " no longer merges into " + rec.Target + ", and branch " + rec.Branch + " is not as ctx left it on the host, so ctx does not replace it",
			"a rebase of that branch by whoever changed it, or the request merging on the host"
	case rec.Conflicted && h.Path != "":
		return "request-conflict", where + " no longer merges into " + rec.Target + ": the hub changed, and ctx never rebases a checkout of your own",
			"git pull --rebase in " + h.Root() + ", then " + push
	case rec.Conflicted:
		return "request-conflict", where + " no longer merges into " + rec.Target + ": the hub changed",
			push + ", which rebases ctx's own branch " + rec.Branch + " and updates the request"
	case rec.Open:
		return "request", "in " + where + " until " + rec.Target + " holds it", "the " + kind + " merging on the host"
	case rec.URL != "":
		return "request", "on " + where + ", with no " + kind + " open yet", "opening the " + kind + " at " + rec.URL + ", then its merge"
	}
	return "request", "on " + where + ", with no request open yet", "opening a request for that branch on the hub's host, then its merge"
}

// requestCommand is `ctx pending request <step> --hub H`, the steps bin/ctx-promote runs for a request while it
// holds the hub's lock:
//   - sweep: ask the host what the open requests end in and forget the ones the hub's branch holds, after
//     bin/ctx-promote fetched it; one line for each says so;
//   - name --dir D [--id own]: the branch and the one-line title for D's commits, and with --id own the commit
//     the writer's branch on the host should hold, when the checkout already has a request;
//   - open --dir D --branch B --title T [--id own] [--host K] [--why rule] [--took REFS], the host's answer to
//     the push on standard input: open the request where the push did not, record it, say what happened;
//   - list: the requests of a clone ctx manages, as id, branch, commit and merges, conflict, or changed when
//     somebody else changed the branch on the host, so that replaying ctx's commits is of no use;
//   - refreshed --dir D --id ID: D's rebased commits replaced the writer's branch;
//   - changed --id ID: the writer's branch is not as ctx left it on the host, so ctx did not replace it;
//   - landed --id ID: the hub's branch holds the request's commits;
//   - forget --id ID: the writer's branch is gone from the host.
func requestCommand(h Hub, step string, a requestArgs, now time.Time) (int, error) {
	switch step {
	case "sweep":
		over, err := sweepRequests(h, fetchRequestHeads(h))
		for _, l := range over {
			fmt.Fprintln(pendingOut, l)
		}
		if err != nil {
			return 1, err
		}
		return 0, nil
	case "name":
		if a.Dir == "" {
			return 2, fmt.Errorf("ctx pending request name needs --dir")
		}
		branch, title, err := requestName(a.Dir, "origin/"+h.Branch, now)
		if err != nil {
			return 1, err
		}
		held := ""
		if rec, ok := loadWaits(h.Name).Requests[a.ID]; ok && a.ID != "" {
			if rec.Merged {
				return 1, fmt.Errorf("%s holds these commits since their request merged: run git pull --rebase in %s first", rec.Target, h.Root())
			}
			branch, held = rec.Branch, rec.Tip
		}
		fmt.Fprintf(pendingOut, "%s\t%s\t%s\n", branch, title, held)
		return 0, nil
	case "rule":
		if a.Dir == "" {
			return 2, fmt.Errorf("ctx pending request rule needs --dir")
		}
		if base := "origin/" + h.Branch; learned(a.Dir, base) && othersWrite(a.Dir, base) {
			fmt.Fprintln(pendingOut, "request")
		}
		return 0, nil
	case "note":
		if a.Dir == "" {
			return 2, fmt.Errorf("ctx pending request note needs --dir")
		}
		if note := requestNote(a.Dir, "origin/"+h.Branch); note != "" {
			fmt.Fprintln(pendingOut, note)
		}
		return 0, nil
	case "open":
		if a.Dir == "" || a.Branch == "" {
			return 2, fmt.Errorf("ctx pending request open needs --dir and --branch")
		}
		if a.ID == "" {
			a.ID = fmt.Sprintf("%s-%d", now.Format("20060102-150405"), os.Getpid())
		}
		lines, err := openRequest(h, a)
		if err != nil {
			return 1, err
		}
		fmt.Fprintln(pendingOut, strings.Join(lines, "\n"))
		return 0, nil
	case "list":
		if h.Path != "" {
			return 0, nil
		}
		refs, err := gitCmd(h.Root(), "for-each-ref", "--sort=refname", "--format=%(refname) %(objectname)", requestRefs(h.Name))
		if err != nil {
			return 1, fmt.Errorf("git for-each-ref in %s: %s", h.Root(), refs)
		}
		w := loadWaits(h.Name)
		for _, l := range strings.Split(refs, "\n") {
			ref, tip, ok := strings.Cut(l, " ")
			id := strings.TrimPrefix(ref, requestRefs(h.Name))
			if rec, known := w.Requests[id]; ok && known {
				state := "merges"
				switch {
				case rec.heldThere():
					state = "changed"
				case rec.Conflicted:
					state = "conflict"
				}
				fmt.Fprintf(pendingOut, "%s\t%s\t%s\t%s\n", id, rec.Branch, tip, state)
			}
		}
		return 0, nil
	case "refreshed", "changed", "landed", "forget":
		w := loadWaits(h.Name)
		rec, ok := w.Requests[a.ID]
		if !ok {
			return 1, fmt.Errorf("hub %s has no request %s", h.Name, a.ID)
		}
		switch step {
		case "forget":
			delete(w.Requests, a.ID)
		case "changed":
			rec.Changed = true
			w.Requests[a.ID] = rec
		case "landed":
			if h.Path == "" {
				dropRequest(h, w, a.ID)
			}
			delete(w.Requests, a.ID)
			fmt.Fprintln(pendingOut, rec.over())
		default:
			tip, err := gitCmd(a.Dir, "rev-parse", "HEAD")
			if err != nil || a.Dir == "" {
				return 1, fmt.Errorf("git rev-parse HEAD in %s: %s", a.Dir, tip)
			}
			if out, err := gitCmd(a.Dir, "update-ref", requestRefs(h.Name)+a.ID, tip); err != nil {
				return 1, fmt.Errorf("git update-ref: %s", out)
			}
			rec.Tip, rec.Head, rec.Conflicted, rec.Changed = tip, "", false, false
			w.Requests[a.ID] = rec
			fmt.Fprintf(pendingOut, "rebased branch %s onto %s and pushed %s: %s merges again\n", rec.Branch, rec.Target, tip[:7], rec.named())
		}
		return 0, saveWaits(h.Name, w)
	}
	return 2, fmt.Errorf("unknown request step %q", step)
}
