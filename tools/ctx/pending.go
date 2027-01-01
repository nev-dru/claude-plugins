package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

// A commit ctx made for a hub waits while the hub's branch does not hold it: under refs/ctx/pending/<hub>/ in a
// clone ctx manages, under refs/ctx/request/<hub>/ there once it is in a request, or ahead of its upstream in the
// user's own checkout. Until its session publishes it or cleans up, only the session's checkout under
// ~/.config/ctx/promote holds it. This file keeps why each one waits and prints the pending list; settle.go settles
// the conflicts bin/ctx-promote meets when it replays one, and request.go keeps the requests. A person can make a hub
// read-only while a commit waits there: bin/ctx-promote then takes no command for the hub, and the list says so.

// pendingOut is where ctx pending prints; tests capture it.
var pendingOut io.Writer = os.Stdout

// waitRecord is why one commit waits, as the last try to push it found.
type waitRecord struct {
	Reason    string     `json:"reason"` // asks | refused | moved | unreachable | rule | scan
	Detail    string     `json:"detail,omitempty"`
	Conflicts []conflict `json:"conflicts,omitempty"` // asks: the files that wait for an answer
}

// waits is one hub's ~/.config/ctx/hubs/<hub>.waits.json.
type waits struct {
	Commits  map[string]waitRecord    `json:"commits"`            // full commit id → why it waits
	Answers  map[string]string        `json:"answers,omitempty"`  // conflict id → top | theirs | dispute
	Requests map[string]requestRecord `json:"requests,omitempty"` // request id → the writer's branch and its request
	Dropped  []string                 `json:"dropped,omitempty"`  // full ids of commits the person took back while others share their ref
}

func waitsPath(hub string) string { return filepath.Join(hubsDir(), hub+".waits.json") }

func loadWaits(hub string) waits {
	w := waits{}
	if b, err := os.ReadFile(waitsPath(hub)); err == nil {
		json.Unmarshal(b, &w)
	}
	if w.Commits == nil {
		w.Commits = map[string]waitRecord{}
	}
	if w.Answers == nil {
		w.Answers = map[string]string{}
	}
	if w.Requests == nil {
		w.Requests = map[string]requestRecord{}
	}
	return w
}

// saveWaits writes the file with mode 0600, because a conflict holds note text, and removes it once empty.
func saveWaits(hub string, w waits) error {
	p := waitsPath(hub)
	if len(w.Commits) == 0 && len(w.Answers) == 0 && len(w.Requests) == 0 && len(w.Dropped) == 0 {
		if err := os.Remove(p); err != nil && !os.IsNotExist(err) {
			return err
		}
		return nil
	}
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		return err
	}
	b, err := json.MarshalIndent(w, "", "  ")
	if err != nil {
		return err
	}
	tmp := p + ".tmp"
	if err := os.WriteFile(tmp, append(b, '\n'), 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, p)
}

// heldCommit is one commit the hub's branch does not hold yet. Request names the request it waits in, if any, and
// Checkout the folder of the session's checkout while nothing else holds it.
type heldCommit struct{ SHA, Subject, Request, Checkout string }

// publish is the command that publishes a commit only its session's checkout holds. It works from any session.
func (c heldCommit) publish(hub string) string {
	return "ctx-promote publish " + hub + " " + shellWord(c.Checkout) + " main"
}

// readHeld lists the commits made for h that its branch does not hold yet, less the ones the person took back: the ones
// in a request first, then the pending ones, each group oldest first. The error says that git could not read some, as
// when this computer has no copy of the hub's branch to compare them with. unread is how many refs keep those, or 0
// when ctx cannot tell.
func readHeld(h Hub) (held []heldCommit, unread int, err error) {
	root := h.Root()
	record := loadWaits(h.Name)
	type span struct{ commits, request string }
	var spans []span
	if h.Path == "" {
		refs, err := gitCmd(root, "for-each-ref", "--sort=refname", "--format=%(refname)", requestRefs(h.Name), "refs/ctx/pending/"+h.Name+"/")
		if err != nil {
			return nil, 0, gitSaid(refs)
		}
		if refs == "" {
			return nil, 0, nil
		}
		var pending []span
		for _, r := range strings.Split(refs, "\n") {
			if id, ok := strings.CutPrefix(r, requestRefs(h.Name)); ok {
				spans = append(spans, span{"origin/" + h.Branch + ".." + r, id})
			} else {
				pending = append(pending, span{"origin/" + h.Branch + ".." + r, ""})
			}
		}
		spans = append(spans, pending...)
	} else {
		if rec, ok := record.Requests[ownRequest]; ok {
			spans = append(spans, span{"origin/" + h.Branch + ".." + rec.Tip, ownRequest})
		}
		spans = append(spans, span{ownAhead(h), ""})
	}
	seen := map[string]bool{}
	var out []heldCommit
	for _, sp := range spans {
		commits, failed := commitsIn(root, sp.commits)
		if failed != nil {
			unread, err = unread+1, failed
			continue
		}
		for _, c := range commits {
			if seen[c.SHA] || slices.Contains(record.Dropped, c.SHA) {
				continue
			}
			seen[c.SHA] = true
			c.Request = sp.request
			out = append(out, c)
		}
	}
	if h.Path == "" {
		return out, unread, err
	}
	// A checkout of the person's own holds what its copy of the hub's branch is ahead by and nothing else: a commit
	// of the request that their rebase replaced is no longer theirs to push, and git may have deleted it since.
	ahead, err := gitCmd(root, "rev-list", ownAhead(h))
	if err != nil {
		known, _ := gitCmd(root, "for-each-ref", "--format=%(refname)", "refs/heads/"+h.Branch, "refs/remotes/origin/"+h.Branch)
		if known == "refs/remotes/origin/"+h.Branch {
			return nil, 0, nil // bin/ctx-promote commits on the hub's branch alone, and this checkout has none
		}
		return nil, 0, gitSaid(ahead)
	}
	var mine []heldCommit
	for _, c := range out {
		if strings.Contains("\n"+ahead+"\n", "\n"+c.SHA+"\n") {
			mine = append(mine, c)
		}
	}
	return mine, 0, nil
}

// commitsIn lists the commits git log reads for revs, oldest first.
func commitsIn(root string, revs ...string) ([]heldCommit, error) {
	log, err := gitCmd(root, append([]string{"log", "--reverse", "--format=%H%x09%s"}, revs...)...)
	if err != nil {
		return nil, gitSaid(log)
	}
	var out []heldCommit
	for _, l := range strings.Split(log, "\n") {
		if sha, subject, ok := strings.Cut(l, "\t"); ok {
			out = append(out, heldCommit{SHA: sha, Subject: subject})
		}
	}
	return out, nil
}

// gitSaid is the error for a git command that failed, in the line that says why. Warnings can come before it, as when a
// partial clone first asks the host for what it lacks.
func gitSaid(out string) error {
	lines := strings.Split(out, "\n")
	for _, l := range lines {
		if strings.HasPrefix(l, "fatal: ") || strings.HasPrefix(l, "error: ") {
			return fmt.Errorf("git says %s", l)
		}
	}
	return fmt.Errorf("git says %s", lines[0])
}

// replayRe matches the folder name, after the hub's, of a checkout that bin/ctx-promote replays kept commits in. A push
// that was cut off leaves copies there, and a ref still holds each original.
var replayRe = regexp.MustCompile(`^(retry|request|drop)-[0-9]`)

// sessionRe matches that name for a checkout bin/ctx-promote start made.
var sessionRe = regexp.MustCompile(`^[0-9]{8}-[0-9]{6}-[0-9]+$`)

// unreadCheckout is a session's checkout that git cannot read, and why. A note that only it holds cannot be listed.
type unreadCheckout struct {
	Dir string
	Why error
}

// unpublishedCommits lists the commits that only a session's checkout of h's clone holds, because the session has not
// published them: the commits of one checkout together, oldest first. bin/ctx-promote gives a commit a ref at publish
// or cleanup. A commit on any branch of the host does not count, as in bin/ctx-promote's keep_pending. unread are the
// checkouts git cannot read, and the error says that ctx could not look for checkouts at all.
func unpublishedCommits(h Hub) (out []heldCommit, unread []unreadCheckout, err error) {
	if h.Path != "" {
		return nil, nil, nil // a session writes into a checkout of the person's own directly
	}
	// git prints a worktree's real path, and the person's ~/.config can be a symbolic link.
	promote, err := filepath.EvalSymlinks(filepath.Join(localCtxDir(), "promote"))
	if os.IsNotExist(err) {
		return nil, nil, nil
	} else if err != nil {
		return nil, nil, err
	}
	folders, err := os.ReadDir(promote)
	if err != nil {
		return nil, nil, err
	}
	list, err := gitCmd(h.Root(), "worktree", "list", "--porcelain")
	if err != nil {
		return nil, nil, gitSaid(list)
	}
	dir := ""
	for _, l := range strings.Split(list, "\n") {
		if path, ok := strings.CutPrefix(l, "worktree "); ok {
			dir = path
			continue
		}
		head, ok := strings.CutPrefix(l, "HEAD ")
		// git lists a worktree whose folder somebody deleted until the next prune.
		if !ok || filepath.Dir(dir) != promote || !dirExists(dir) || replayRe.MatchString(strings.TrimPrefix(filepath.Base(dir), h.Name+"-")) {
			continue
		}
		commits, err := commitsIn(h.Root(), head, "--not", "--remotes", "--glob=refs/ctx/*")
		if err != nil {
			unread = append(unread, unreadCheckout{dir, err})
			continue
		}
		for _, c := range commits {
			c.Checkout = dir
			out = append(out, c)
		}
	}
	// git leaves a checkout out of its list without a word when its own record of it is damaged, and the next prune
	// deletes that record. A cleanup can have removed a folder since it was read above.
	for _, f := range folders {
		dir := filepath.Join(promote, f.Name())
		id, ours := strings.CutPrefix(f.Name(), h.Name+"-")
		if ours && sessionRe.MatchString(id) && !strings.Contains("\n"+list+"\n", "\nworktree "+dir+"\n") && dirExists(dir) {
			unread = append(unread, unreadCheckout{dir, fmt.Errorf("the hub's clone has no record of %s", f.Name())})
		}
	}
	return out, unread, nil
}

// waitingCommit is one commit of the pending list: why it waits and what clears it. The reason unlisted stands for all
// the commits git could not compare with the hub's branch, and unreadable for a session's checkout git cannot read, which
// may hold a note or none, so these rows name no commit.
type waitingCommit struct {
	Hub       string     `json:"hub,omitempty"`
	Commit    string     `json:"commit"`
	Subject   string     `json:"subject"`
	Reason    string     `json:"reason"` // unsent | asks | behind | request | request-conflict | request-merged | refused | moved | unreachable | rule | scan | unpublished | unlisted | unreadable
	Why       string     `json:"why"`
	Clears    string     `json:"clears"`
	Conflicts []conflict `json:"conflicts,omitempty"`
	Count     int        `json:"count,omitempty"` // unlisted: how many refs keep such commits; 0 when ctx cannot tell
}

// name is the line of the pending list that says which commit w is about.
func (w waitingCommit) name() string {
	switch {
	case w.Reason == "unreadable":
		return "a note may wait where ctx cannot list it"
	case w.Reason != "unlisted":
		return w.Commit + " " + w.Subject
	case w.Count == 0:
		return "ctx cannot list the commits"
	}
	return "ctx cannot list " + countOf(w.Count, "commit", "commits")
}

// waitingCount is how many commits ws stands for, as far as ctx can tell.
func waitingCount(ws []waitingCommit) int {
	n := 0
	for _, w := range ws {
		switch w.Reason {
		case "unlisted":
			n += w.Count
		case "unreadable":
		default:
			n++
		}
	}
	return n
}

// mayHoldWaiting says that commits can wait for h, whatever its mode: it has a git host and a folder here.
func mayHoldWaiting(h Hub) bool { return h.Git != "" && isClone(h.Root()) }

// editableFirst goes before a bin/ctx-promote command for a hub in this mode, so that the command works as printed.
func editableFirst(hub, mode string) string {
	if mode != "read-only" {
		return ""
	}
	return "ctx hub set " + hub + " mode=editable && "
}

func pushCommand(h Hub) string { return editableFirst(h.Name, h.Mode) + "ctx-promote push " + h.Name }

// waitingCommits is h's pending list: the commits in a request, then the pending ones, then the ones whose session has
// not published them, each group oldest first, then the checkouts git cannot read.
func waitingCommits(h Hub) []waitingCommit {
	out := keptWaits(h)
	unpublished, unread, err := unpublishedCommits(h)
	first := editableFirst(h.Name, h.Mode)
	for _, c := range unpublished {
		out = append(out, waitingCommit{Commit: c.SHA[:7], Subject: c.Subject, Reason: "unpublished",
			Why: "the session that wrote it has not pushed it yet; if that session is still open, finish there", Clears: first + c.publish(h.Name)})
	}
	for _, u := range unread {
		out = append(out, waitingCommit{Reason: "unreadable", Why: "git cannot read a session's checkout (" + u.Why.Error() + ")",
			Clears: "copy any note you still want out of " + u.Dir + ", then delete that folder"})
	}
	// A clone git cannot read at all has its row from keptWaits already.
	if err != nil && !slices.ContainsFunc(out, func(w waitingCommit) bool { return w.Reason == "unlisted" }) {
		promote := filepath.Join(localCtxDir(), "promote")
		out = append(out, waitingCommit{Reason: "unreadable", Why: "ctx cannot look into the sessions' checkouts (" + err.Error() + ")",
			Clears: "make " + promote + " a folder you can read"})
	}
	for i := range out {
		// Not every commit needs a push: a request that merges on the host clears in a read-only hub too.
		if first != "" && strings.Contains(out[i].Clears, first) {
			out[i].Why += " (the hub is read-only: it must be made editable before this can be pushed)"
		}
	}
	return out
}

// keptWaits is waitingCommits for the commits that a ref or the person's own checkout keeps.
// A commit with no record was never tried: the person said not yet, or the session ended first. The commits
// after one that asks are replayed in order, so they wait on the same answer; each request is replayed by
// itself, so a question in one holds no other.
func keptWaits(h Hub) []waitingCommit {
	w := loadWaits(h.Name)
	// A read-only folder of the person's own can be any repository they work in, and its commits are then no notes. One
	// waits there only when ctx tried to push it for them or put it in a request.
	recordedOnly := h.Path != "" && h.Mode == "read-only"
	if recordedOnly && len(w.Commits) == 0 && len(w.Requests) == 0 {
		return nil
	}
	held, unread, err := readHeld(h)
	if recordedOnly {
		held = slices.DeleteFunc(held, func(c heldCommit) bool {
			_, tried := w.Commits[c.SHA]
			return !tried && c.Request == ""
		})
	}
	var out []waitingCommit
	if err != nil {
		// ctx hub set does not fetch, so a branch the host has can be missing here too, until the next sync.
		out = append(out, waitingCommit{Reason: "unlisted", Count: unread,
			Why:    "git cannot compare what waits here with the hub's branch " + h.Branch + " (" + err.Error() + ")",
			Clears: "ctx sync --hub " + h.Name + ", which fetches that branch; if the hub has another one, set it first: ctx hub set " + h.Name + " branch=<name>"})
	}
	if len(held) == 0 {
		return out
	}
	push := pushCommand(h)
	if h.Path != "" && neverPushed(h) {
		push = "the hub's first push, which is yours to make: " + firstPush(h)
	}
	asking, group := "", ""
	for _, c := range held {
		if c.Request != group {
			asking, group = "", c.Request
		}
		wc := waitingCommit{Commit: c.SHA[:7], Subject: c.Subject, Reason: "unsent", Why: "not pushed yet", Clears: push}
		rec := w.Commits[c.SHA]
		req, requested := w.Requests[c.Request]
		if req.heldThere() {
			rec = waitRecord{} // the host merges somebody else's commit now: an answer about ctx's own changes nothing
		}
		switch {
		case rec.Reason == "asks" && len(rec.Conflicts) > 0:
			var notes, cmds []string
			for _, k := range rec.Conflicts {
				notes = append(notes, k.Note)
				cmds = append(cmds, "ctx-promote resolve "+h.Name+" "+k.ID+" "+strings.Join(k.Answers, "|"))
			}
			wc.Reason, wc.Why, wc.Clears = "asks", strings.Join(notes, " and ")+" changed on the hub and here", editableFirst(h.Name, h.Mode)+strings.Join(cmds, "; ")
			wc.Conflicts = rec.Conflicts
			asking = wc.Commit
		case asking != "":
			wc.Reason, wc.Why, wc.Clears = "behind", "it is pushed after "+asking+", which waits for an answer", "the answer "+asking+" waits for"
		case requested:
			wc.Reason, wc.Why, wc.Clears = requestWait(h, req)
		case rec.Reason == "refused":
			wc.Reason, wc.Why, wc.Clears = "refused", "the host refused the push: "+rec.Detail, push+", once the host allows the push"
		case rec.Reason == "moved" && h.Path != "":
			wc.Reason, wc.Why, wc.Clears = "moved", "the hub's branch moved, and ctx never pulls a checkout of your own", "git pull in "+h.Root()+", then "+push
		case rec.Reason == "moved":
			wc.Reason, wc.Why = "moved", "the hub's branch moved during every try ("+rec.Detail+")"
		case rec.Reason == "unreachable":
			wc.Reason, wc.Why = "unreachable", "the hub could not be reached: "+rec.Detail
		case rec.Reason == "rule":
			wc.Reason, wc.Why, wc.Clears = "rule", "the hub's publish rule cannot be read: "+rec.Detail, "a HUB.md on the hub that says publish: push or publish: request, then "+push
		case rec.Reason == "scan":
			wc.Reason, wc.Why, wc.Clears = "scan", "the scan found a problem in what would be pushed", push+", which prints the scan's hits, once the scan passes"
		}
		out = append(out, wc)
	}
	return out
}

// waitingHead is the line over a hub's waiting commits: how many, and whether they wait to be pushed (from a
// clone ctx manages, or from a checkout of the person's own) or all wait in a request.
func waitingHead(hub string, own bool, ws []waitingCommit) string {
	n, requested := waitingCount(ws), 0
	for _, w := range ws {
		if w.Reason == "request" || w.Reason == "request-conflict" {
			requested++
		}
	}
	switch {
	case n == 0:
		return hub + ": some commits may wait to be pushed"
	case requested == n:
		return hub + ": " + countOf(n, "commit in a request", "commits in a request")
	case own:
		return hub + ": " + countOf(n, "commit not pushed", "commits not pushed")
	}
	return hub + ": " + countOf(n, "commit pending", "commits pending")
}

// takeBackLine ends a hub's part of the pending list. A request closed without merging looks to git like one that still
// waits, so only the person can say that a note there is over.
func takeBackLine(hub, mode string) string {
	return "  no longer wanted, or its request was closed: " + editableFirst(hub, mode) + "ctx-promote drop " + hub + " <commit>, which shows its text first"
}

// waitingText is the pending list as ctx status and ctx pending print it under a hub's line.
func waitingText(ws []waitingCommit) []string {
	var out []string
	for _, w := range ws {
		out = append(out, "  "+w.name(), "    waits: "+w.Why, "    clears: "+w.Clears)
	}
	return out
}

// hubWaits is a hub's whole part of the pending list, as ctx status and ctx pending print it.
func hubWaits(hub, mode string, own bool, ws []waitingCommit) []string {
	out := append([]string{waitingHead(hub, own, ws)}, waitingText(ws)...)
	// ctx-promote drop needs the id of a commit on the list.
	if slices.ContainsFunc(ws, func(w waitingCommit) bool { return w.Commit != "" }) {
		out = append(out, takeBackLine(hub, mode))
	}
	return out
}

// noteWait records why h's waiting commits wait (reason "" records nothing) and forgets the commits that no
// longer wait, the requests the hub's branch now holds among them. A commit that asks keeps its question: the
// push that failed did not answer it. A commit in a request waits for its request, whatever a later push of
// other commits met.
func noteWait(h Hub, reason, detail string) error {
	if _, err := sweepRequests(h, nil); err != nil {
		return err
	}
	w := loadWaits(h.Name)
	held, _, unread := readHeld(h)
	keep := map[string]waitRecord{}
	if unread != nil {
		maps.Copy(keep, w.Commits) // git cannot say which of them no longer wait
	}
	for _, c := range held {
		rec, ok := w.Commits[c.SHA]
		if c.Request != "" {
			ok = ok && rec.Reason == "asks"
		} else if reason != "" && rec.Reason != "asks" {
			rec, ok = waitRecord{Reason: reason, Detail: detail}, true
		}
		if ok {
			keep[c.SHA] = rec
		}
	}
	w.Commits = keep
	forgetDropped(h, &w)
	if len(held) == 0 && unread == nil {
		w.Answers = map[string]string{}
	}
	return saveWaits(h.Name, w)
}

// answerConflict keeps the person's answer to one open question; the next replay applies it.
func answerConflict(h Hub, id, answer string) error {
	w := loadWaits(h.Name)
	for _, rec := range w.Commits {
		for _, k := range rec.Conflicts {
			if k.ID != id {
				continue
			}
			if !slices.Contains(k.Answers, answer) {
				return fmt.Errorf("%s cannot take %q (its answers: %s)", k.Note, answer, strings.Join(k.Answers, ", "))
			}
			w.Answers[id] = answer
			return saveWaits(h.Name, w)
		}
	}
	return fmt.Errorf("hub %s has no open question %s (ctx pending --hub %s lists them)", h.Name, id, h.Name)
}

const pendingUsage = "usage: ctx pending [--hub H] [--json]"

// pendingCommand is `ctx pending [--hub H] [--json]`, the pending list, which names read-only hubs too, and the steps
// bin/ctx-promote runs for an editable one:
// refusal --words W (exit 0 and gitlab, github or other when a host's words say the branch is protected), and,
// while it holds the hub's lock, settle --hub H --dir WORKTREE (exit 3 when a conflict needs the person's
// answer, printed as JSON), note --hub H [--reason R --detail D], answer --hub H ID top|theirs|dispute,
// request <step> --hub H (requestCommand), drop --hub H COMMIT (dropCommand) and dropped --hub H, the commits no replay
// may send because the person took them back.
func pendingCommand(args []string) (int, error) {
	sub := "list"
	if len(args) > 0 && !strings.HasPrefix(args[0], "-") {
		sub, args = args[0], args[1:]
	}
	fs := flag.NewFlagSet("pending", flag.ContinueOnError)
	hubName := fs.String("hub", "", "")
	asJSON := fs.Bool("json", false, "")
	dir := fs.String("dir", "", "")
	reason := fs.String("reason", "", "")
	detail := fs.String("detail", "", "")
	words := fs.String("words", "", "")
	id := fs.String("id", "", "")
	branch := fs.String("branch", "", "")
	title := fs.String("title", "", "")
	host := fs.String("host", "", "")
	why := fs.String("why", "", "")
	took := fs.String("took", "", "")
	flagArgs, pos := splitArgs(fs, args)
	if err := fs.Parse(flagArgs); err != nil {
		return 2, err
	}
	if sub == "refusal" {
		host, ok := protectedRefusal(*words)
		if !ok {
			return 1, nil
		}
		if host == "" {
			host = "other"
		}
		fmt.Fprintln(pendingOut, host)
		return 0, nil
	}
	kind := "editable git hub"
	if sub == "list" {
		kind = "git hub"
	}
	var hubs []Hub
	for _, h := range resolvedHubs() {
		if (*hubName == "" || h.Name == *hubName) && mayHoldWaiting(h) && (h.Mode == "editable" || sub == "list") {
			hubs = append(hubs, h)
		}
	}
	if *hubName != "" && len(hubs) == 0 {
		return 2, fmt.Errorf("no %s named %s (ctx hub list)", kind, *hubName)
	}
	if sub != "list" && *hubName == "" {
		return 2, fmt.Errorf("ctx pending %s needs --hub", sub)
	}
	switch sub {
	case "list":
		if len(pos) > 0 {
			return 2, fmt.Errorf("%s", pendingUsage)
		}
		all := []waitingCommit{}
		var text []string
		for _, h := range hubs {
			ws := waitingCommits(h)
			if len(ws) == 0 {
				continue
			}
			text = append(text, hubWaits(h.Name, h.Mode, h.Path != "", ws)...)
			for _, w := range ws {
				w.Hub = h.Name
				all = append(all, w)
			}
		}
		if *asJSON {
			b, _ := json.MarshalIndent(all, "", "  ")
			fmt.Fprintln(pendingOut, string(b))
		} else if len(text) == 0 {
			fmt.Fprintln(pendingOut, "nothing pending")
		} else {
			fmt.Fprintln(pendingOut, strings.Join(text, "\n"))
		}
		return 0, nil
	case "settle":
		ask, did, err := settle(hubs[0], *dir, time.Now())
		if err != nil {
			return 1, err
		}
		for _, d := range did {
			fmt.Fprintln(os.Stderr, "ctx: "+d)
		}
		if ask == nil {
			return 0, nil
		}
		b, _ := json.MarshalIndent(ask, "", "  ")
		fmt.Fprintln(pendingOut, string(b))
		return 3, nil
	case "note":
		switch *reason {
		case "", "refused", "moved", "unreachable", "rule", "scan":
		default:
			return 2, fmt.Errorf("reason must be refused, moved, unreachable, rule or scan, got %q", *reason)
		}
		if err := noteWait(hubs[0], *reason, *detail); err != nil {
			return 1, err
		}
		return 0, nil
	case "request":
		if len(pos) != 1 {
			return 2, fmt.Errorf("usage: ctx pending request sweep|name|rule|note|open|list|refreshed|changed|landed|forget --hub H")
		}
		a := requestArgs{Dir: *dir, ID: *id, Branch: *branch, Title: *title, Why: *why, Took: strings.Fields(*took)}
		if *host == "gitlab" || *host == "github" {
			a.Host = *host
		}
		if pos[0] == "open" {
			answer, err := io.ReadAll(os.Stdin)
			if err != nil {
				return 1, err
			}
			a.Answer = string(answer)
		}
		return requestCommand(hubs[0], pos[0], a, time.Now())
	case "drop":
		lines, err := dropCommand(hubs[0], pos, *why, *dir)
		if err != nil {
			return 1, err
		}
		fmt.Fprintln(pendingOut, strings.Join(lines, "\n"))
		return 0, nil
	case "dropped":
		for _, sha := range loadWaits(hubs[0].Name).Dropped {
			fmt.Fprintln(pendingOut, sha)
		}
		return 0, nil
	case "answer":
		if len(pos) != 2 {
			return 2, fmt.Errorf("usage: ctx pending answer --hub H ID top|theirs|dispute")
		}
		if err := answerConflict(hubs[0], pos[0], pos[1]); err != nil {
			return 1, err
		}
		return 0, nil
	}
	return 2, fmt.Errorf("unknown pending command %q; %s", sub, pendingUsage)
}

func countOf(n int, one, many string) string {
	if n == 1 {
		return "1 " + one
	}
	return fmt.Sprintf("%d %s", n, many)
}
