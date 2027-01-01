package main

import (
	"fmt"
	"regexp"
	"slices"
	"strings"
)

// A person can take back a commit that waits to reach its hub: one they no longer want to share, one the host keeps
// refusing, or one whose request was closed without merging, which git alone does not show. bin/ctx-promote drop
// prints the commit's text and drops it only on an answer. "here" lets go of ctx's own copy and leaves the host as it
// is; "host" also takes the commit off the writer's branch there. A commit that shares its ref with others stays in
// that ref until they have left it: waits.Dropped keeps it off the pending list and out of every replay until then.

var commitIDRe = regexp.MustCompile(`^[0-9a-f]{7,40}$`)

// heldByID is the one of h's waiting commits whose id starts with id.
func heldByID(h Hub, held []heldCommit, id string) (heldCommit, error) {
	var found []heldCommit
	for _, c := range held {
		if commitIDRe.MatchString(id) && strings.HasPrefix(c.SHA, id) {
			found = append(found, c)
		}
	}
	if len(found) != 1 {
		return heldCommit{}, fmt.Errorf("%q names no single commit that waits for hub %s (ctx pending --hub %s lists them)", id, h.Name, h.Name)
	}
	return found[0], nil
}

// changedFiles maps each file a commit changes to git's letter for the change: A for a new file, D for a removed one.
func changedFiles(root, sha string) (map[string]string, []string, error) {
	list, err := gitText(root, "show", "--format=", "--name-status", "--no-renames", "-z", sha)
	if err != nil {
		return nil, nil, fmt.Errorf("could not read commit %s in %s: %w", sha[:7], root, err)
	}
	how, paths := map[string]string{}, []string{}
	fields := strings.Split(strings.Trim(list, "\x00\n"), "\x00")
	for i := 0; i+1 < len(fields); i += 2 {
		how[fields[i+1]] = fields[i]
		paths = append(paths, fields[i+1])
	}
	return how, paths, nil
}

// commitText is what a commit would bring to the hub, as the person reads it before they answer: a new file whole, any
// other file as the lines that change. An agent reads it too, so hidden characters are named instead of printed.
func commitText(root, sha string) ([]string, error) {
	how, paths, err := changedFiles(root, sha)
	if err != nil {
		return nil, err
	}
	if len(paths) == 0 {
		return []string{"", "  It changes no file of its own."}, nil
	}
	var out []string
	for _, p := range paths {
		head, args := p+", changed lines:", []string{"--literal-pathspecs", "show", "--format=", "--no-renames", "--no-color", "--no-ext-diff", sha, "--", p}
		switch how[p] {
		case "A":
			head, args = p+", a new file:", []string{"show", sha + ":" + p}
		case "D":
			head = p + ", removed:"
		}
		text, err := gitText(root, args...)
		if err != nil {
			return nil, fmt.Errorf("could not read %s in commit %s in %s: %w", p, sha[:7], root, err)
		}
		if at := strings.Index(text, "\n@@ "); how[p] != "A" && at >= 0 {
			text = text[at+1:] // past git's own header, which names the file again
		}
		text, runs := splitHidden(text)
		if strings.Contains(text, "\x00") {
			text = fmt.Sprintf("(not text: %d bytes)", len(text))
		}
		out = append(out, "", "  "+withoutHidden(head))
		for _, l := range fileLines(text) {
			out = append(out, strings.TrimRight("    "+l, " "))
		}
		for _, r := range runs {
			out = append(out, "    (left out here: "+hiddenNames[r.Rule]+" "+codePoints(r.Text)+")")
		}
	}
	return out, nil
}

// builtOnIt is the newest waiting commit that comes after c in one line of history and changes a file c changes too.
// Replayed without c it would raise a question about a text the person took back, so it has to go first. Lines added
// to an append file do not count: settle puts them on the hub without c's.
func builtOnIt(h Hub, held []heldCommit, c heldCommit) (heldCommit, bool, error) {
	root := h.Root()
	mine, _, err := changedFiles(root, c.SHA)
	if err != nil {
		return heldCommit{}, false, err
	}
	for _, later := range slices.Backward(held) {
		if later.SHA == c.SHA {
			continue
		}
		if _, code := gitExit(root, "merge-base", "--is-ancestor", c.SHA, later.SHA); code == 1 {
			continue
		} else if code != 0 {
			return heldCommit{}, false, fmt.Errorf("could not compare commits %s and %s in %s", c.SHA[:7], later.SHA[:7], root)
		}
		_, paths, err := changedFiles(root, later.SHA)
		if err != nil {
			return heldCommit{}, false, err
		}
		appends := appendFiles(root, later.SHA)
		for _, p := range paths {
			if mine[p] == "" {
				continue
			}
			base, _ := gitText(root, "show", later.SHA+"^:"+p)
			text, _ := gitText(root, "show", later.SHA+":"+p)
			if !appends[p] || !onlyAdds(base, text) {
				return later, true, nil
			}
		}
	}
	return heldCommit{}, false, nil
}

// besideIt counts the other waiting commits of c's request.
func besideIt(held []heldCommit, c heldCommit) int {
	n := 0
	for _, o := range held {
		if o.Request == c.Request && o.SHA != c.SHA {
			n++
		}
	}
	return n
}

// closing is what deleting r's branch does to its request: GitLab and GitHub close a request whose branch is gone.
func (r requestRecord) closing() string {
	switch {
	case r.Open:
		return ", which closes " + r.named() + " if it is still open"
	case r.Host != "":
		return ", which closes a " + requestKind(r.Host) + " opened from it"
	}
	return ""
}

// staying is what "here" leaves on the host.
func (r requestRecord) staying() string {
	return "leaves " + r.named() + " as it is on the host: merging it still puts the note on " + r.Target
}

// dropOffer is what bin/ctx-promote drop prints before anything is dropped: the commit's text, why it waits, and the
// answers it can take with what each one does.
func dropOffer(h Hub, held []heldCommit, c heldCommit) ([]string, error) {
	root := h.Root()
	text, err := commitText(root, c.SHA)
	if err != nil {
		return nil, err
	}
	written, _ := gitCmd(root, "log", "-1", "--format=%an, %ad", "--date=short", c.SHA)
	out := []string{c.SHA[:7] + " " + c.Subject, "  written by: " + withoutHidden(written)}
	for _, w := range waitingCommits(h) {
		if w.Commit == c.SHA[:7] {
			out = append(out, "  waits: "+w.Why)
		}
	}
	out = append(append(out, text...), "")
	if h.Path != "" {
		return append(out, ownDrop(h, held, c)...), nil
	}
	if c.Checkout != "" {
		return append(out, "Nothing is dropped yet. Save the text above first if you still want it. To take it back, once the session that wrote it is over:",
			"  ctx-promote cleanup "+h.Name+" "+shellWord(c.Checkout),
			"  ctx-promote drop "+h.Name+" "+c.SHA[:7]+" here"), nil
	}
	later, blocked, err := builtOnIt(h, held, c)
	if err != nil {
		return nil, err
	}
	cmd := "ctx-promote drop " + h.Name + " "
	if blocked {
		return append(out, "Nothing is dropped. "+later.SHA[:7]+" "+later.Subject+" builds on it and waits too: take that one back first",
			"  "+cmd+later.SHA[:7]), nil
	}
	out = append(out, "Nothing is dropped yet. Save the text above first if you still want it. The answers:", "  "+cmd+c.SHA[:7]+" here")
	rec, requested := loadWaits(h.Name).Requests[c.Request]
	if !requested {
		return append(out, "    takes it off this list, and no push sends it"), nil
	}
	out = append(out, "    takes it off this list and "+rec.staying())
	if rec.heldThere() {
		return append(out, "  Branch "+rec.Branch+" holds a commit somebody else added, so ctx does not delete it: close the "+requestKind(rec.Host)+" on the host"), nil
	}
	out = append(out, "  "+cmd+c.SHA[:7]+" host")
	if n := besideIt(held, c); n > 0 {
		return append(out, "    also takes it out of branch "+rec.Branch+" on the host, which keeps "+countOf(n, "other commit", "other commits")), nil
	}
	out = append(out, "    also deletes branch "+rec.Branch+" on the host"+rec.closing())
	if rec.Host != "" {
		out = append(out, "    A closed "+requestKind(rec.Host)+" still shows the text to everyone who can read the repository")
	}
	return out, nil
}

// ownDrop is dropOffer's end for a folder the person works in themselves. ctx never rewrites such a folder, so it
// prints the commands and takes no answer.
func ownDrop(h Hub, held []heldCommit, c heldCommit) []string {
	git := "git -C " + shellWord(h.Root()) + " "
	out := []string{"Nothing is dropped. Hub " + h.Name + " is a folder you work in yourself, and ctx never takes a commit out of it."}
	if _, err := gitCmd(h.Root(), "rev-parse", "--verify", "--quiet", c.SHA+"^"); err != nil {
		return append(out, "It is the first commit of that folder, so there is nothing to go back to: change it there.")
	}
	// With --rebase-merges a teammate's commits that a later pull merged in keep their ids.
	out = append(out, "To take it out:", "  "+git+"rebase --rebase-merges --onto "+c.SHA[:7]+"^ "+c.SHA[:7]+" "+h.Branch)
	rec, requested := loadWaits(h.Name).Requests[ownRequest]
	switch {
	case c.Request != ownRequest || !requested:
	case len(held) > 1:
		out = append(out, "Then, to take it out of branch "+rec.Branch+" on the host:", "  ctx-promote push "+h.Name)
	default:
		out = append(out, "Then, to delete branch "+rec.Branch+" on the host"+rec.closing()+":", "  "+git+"push origin --delete "+rec.Branch)
	}
	return out
}

// dropHeld lets go of c after the person's answer and says what happened to it. onHost is what became of the writer's
// branch there: untouched, deleted, gone before ctx looked, or replaced when it now ends in dir's HEAD, the request's
// other commits without c.
func dropHeld(h Hub, held []heldCommit, c heldCommit, onHost, dir string) ([]string, error) {
	root := h.Root()
	w := loadWaits(h.Name)
	rec, requested := w.Requests[c.Request]
	var said string
	switch onHost {
	case "untouched":
		if requested {
			said = "this " + rec.staying()
		}
	case "deleted":
		said = "deleted branch " + rec.Branch + " on the host" + rec.closing()
	case "gone":
		said = "branch " + rec.Branch + " was already gone from the host"
	case "replaced":
		tip, err := gitCmd(dir, "rev-parse", "HEAD")
		if err != nil || dir == "" {
			return nil, fmt.Errorf("git rev-parse HEAD in %s: %s", dir, tip)
		}
		if out, err := gitCmd(root, "update-ref", requestRefs(h.Name)+c.Request, tip); err != nil {
			return nil, fmt.Errorf("git update-ref: %s", out)
		}
		rec.Tip, rec.Head, rec.Changed = tip, "", false
		w.Requests[c.Request] = rec
		said = fmt.Sprintf("took it out of branch %s on the host, which now ends in %s and keeps %s", rec.Branch, tip[:7],
			countOf(besideIt(held, c), "other commit", "other commits"))
	default:
		return nil, fmt.Errorf("--why must be deleted, gone or replaced, got %q", onHost)
	}
	for _, k := range w.Commits[c.SHA].Conflicts {
		delete(w.Answers, k.ID)
	}
	delete(w.Commits, c.SHA)
	w.Dropped = append(w.Dropped, c.SHA)
	// Saved before a ref goes, so that a commit whose ref outlives this call stays off the list.
	if err := saveWaits(h.Name, w); err != nil {
		return nil, err
	}
	if err := noteWait(h, "", ""); err != nil {
		return nil, err
	}
	out := []string{"dropped " + c.SHA[:7] + " (" + c.Subject + "), and ctx status no longer lists it"}
	if said != "" {
		out = append(out, said)
	}
	return append(out, "git keeps the text until it next clears out that folder: git -C "+shellWord(root)+" show "+c.SHA[:7]), nil
}

// forgetDropped removes each ref of h whose waiting commits were all dropped, and forgets a dropped commit once no ref
// holds it. When git cannot list a ref it changes nothing: a dropped commit must not come back to the list.
func forgetDropped(h Hub, w *waits) {
	if len(w.Dropped) == 0 {
		return
	}
	root := h.Root()
	refs, err := gitCmd(root, "for-each-ref", "--format=%(refname)", requestRefs(h.Name), "refs/ctx/pending/"+h.Name+"/")
	if err != nil {
		return
	}
	var still, over []string
	for _, ref := range strings.Fields(refs) {
		list, err := gitCmd(root, "rev-list", "origin/"+h.Branch+".."+ref)
		if err != nil {
			return
		}
		commits := strings.Fields(list)
		kept := slices.DeleteFunc(slices.Clone(commits), func(c string) bool { return slices.Contains(w.Dropped, c) })
		if len(commits) > 0 && len(kept) == 0 {
			over = append(over, ref)
		} else {
			still = append(still, commits...)
		}
	}
	for _, ref := range over {
		if id, ok := strings.CutPrefix(ref, requestRefs(h.Name)); ok {
			dropRequest(h, *w, id)
		} else {
			gitCmd(root, "update-ref", "-d", ref)
		}
	}
	w.Dropped = slices.DeleteFunc(w.Dropped, func(c string) bool { return !slices.Contains(still, c) })
}

// dropCommand is `ctx pending drop --hub H COMMIT [branch|here|host]`, the steps bin/ctx-promote drop runs, under the
// hub's lock for all but the first:
//   - no answer: print the commit's text and the answers it can take;
//   - branch: the commit's full id, the writer's branch on the host, the commit it holds as ctx left it, and how many
//     other commits wait in it, for a commit that waits in a request;
//   - here: let go of the commit and leave the host as it is;
//   - host --why deleted|gone|replaced [--dir D]: let go of it after bin/ctx-promote took it off the host.
func dropCommand(h Hub, pos []string, why, dir string) ([]string, error) {
	if len(pos) != 1 && len(pos) != 2 {
		return nil, fmt.Errorf("usage: ctx pending drop --hub H COMMIT [here|host]")
	}
	held, _, _ := readHeld(h)
	unpublished, _, _ := unpublishedCommits(h)
	c, err := heldByID(h, slices.Concat(held, unpublished), pos[0])
	if err != nil {
		return nil, err
	}
	if len(pos) == 1 {
		return dropOffer(h, held, c)
	}
	if c.Checkout != "" {
		return nil, fmt.Errorf("only the checkout of the session that wrote %s holds it (ctx-promote drop %s %s prints what takes it back)", c.SHA[:7], h.Name, c.SHA[:7])
	}
	if h.Path != "" {
		return nil, fmt.Errorf("hub %s is a folder you work in yourself, and ctx never takes a commit out of it (ctx-promote drop %s %s prints the command that does)", h.Name, h.Name, c.SHA[:7])
	}
	rec, requested := loadWaits(h.Name).Requests[c.Request]
	if pos[1] != "here" && !requested {
		return nil, fmt.Errorf("%s waits in no request, so nothing of it is on the host: the answer is here", c.SHA[:7])
	}
	if later, blocked, err := builtOnIt(h, held, c); err != nil {
		return nil, err
	} else if blocked {
		return nil, fmt.Errorf("%s %s builds on it and waits too: take that one back first (ctx-promote drop %s %s)", later.SHA[:7], later.Subject, h.Name, later.SHA[:7])
	}
	switch pos[1] {
	case "branch":
		return []string{fmt.Sprintf("%s\t%s\t%s\t%d", c.SHA, rec.Branch, rec.Tip, besideIt(held, c))}, nil
	case "here":
		return dropHeld(h, held, c, "untouched", "")
	case "host":
		return dropHeld(h, held, c, why, dir)
	}
	return nil, fmt.Errorf("the answer is here or host, got %q", pos[1])
}
