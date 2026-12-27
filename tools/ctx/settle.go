package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"sort"
	"strings"
	"time"
)

// conflict is one file that changed both on the hub and in a waiting commit, held for the person's answer.
type conflict struct {
	ID       string   `json:"id"`                  // names this pair of texts: an answer to it settles no other pair
	Note     string   `json:"note"`                // the file's path in the hub
	Theirs   string   `json:"theirs"`              // its text on the hub now, less hidden characters: the agent reads it; "" when the hub no longer has the file
	TheirsBy string   `json:"theirs_by,omitempty"` // who last changed it on the hub, and on which day
	Mine     string   `json:"mine"`                // this writer's text; "" when this writer's commit removes the file
	Answers  []string `json:"answers"`             // of top, theirs and dispute, the ones this file can take
}

// asking is what ctx pending settle prints when a replayed commit needs the person's answer.
type asking struct {
	Hub       string     `json:"hub"`
	Commit    string     `json:"commit"`
	Subject   string     `json:"subject"`
	Conflicts []conflict `json:"conflicts"`
}

// gitText runs git like gitCmd and returns its standard output byte for byte, which a file's content needs.
func gitText(dir string, args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), gitTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, "git", append([]string{"-C", dir}, args...)...)
	cmd.Env = append(os.Environ(), "GIT_TERMINAL_PROMPT=0")
	var out bytes.Buffer
	cmd.Stdout = &out
	err := cmd.Run()
	return out.String(), err
}

// unmergedPaths maps each conflicted path of the worktree's index to its blobs by stage. In a cherry-pick,
// stage 1 is the picked commit's parent, stage 2 the branch being built on and stage 3 the picked commit.
func unmergedPaths(dir string) (map[string][4]string, error) {
	out, err := gitText(dir, "ls-files", "-u", "-z")
	if err != nil {
		return nil, fmt.Errorf("git ls-files -u in %s: %w", dir, err)
	}
	paths := map[string][4]string{}
	for _, rec := range strings.Split(out, "\x00") {
		meta, path, ok := strings.Cut(rec, "\t")
		f := strings.Fields(meta)
		if !ok || len(f) != 3 || len(f[2]) != 1 || f[2][0] < '1' || f[2][0] > '3' {
			continue
		}
		st := paths[path]
		st[f[2][0]-'0'] = f[1]
		paths[path] = st
	}
	return paths, nil
}

// appendFiles names the files a hub's HUB.md appends a line to per note (its append map), read at each revision.
func appendFiles(dir string, revs ...string) map[string]bool {
	out := map[string]bool{}
	for _, rev := range revs {
		text, err := gitText(dir, "show", rev+":HUB.md")
		if err != nil {
			continue
		}
		if spec, err := parseHubSpec(text); err == nil {
			for _, f := range spec.Append {
				out[filepath.ToSlash(filepath.Clean(f))] = true
			}
		}
	}
	return out
}

func fileLines(s string) []string {
	if s = strings.TrimRight(s, "\n"); s == "" {
		return nil
	}
	return strings.Split(s, "\n")
}

// onlyAdds: mine still holds every line of base, so the writer's commit did nothing to the file but add lines.
func onlyAdds(base, mine string) bool {
	left := map[string]int{}
	for _, l := range fileLines(mine) {
		left[l]++
	}
	for _, l := range fileLines(base) {
		if left[l] == 0 {
			return false
		}
		left[l]--
	}
	return true
}

// mergeAppend settles an append file: the hub's lines stay as they are and in their order, and the lines this
// writer's commit added to base follow them. renamed maps a wikilink target this writer's note had to the one it
// was filed under. A line the hub already holds is not added again: a commit replayed a second time adds nothing.
func mergeAppend(base, theirs, mine string, renamed map[string]string) string {
	left := map[string]int{}
	for _, l := range fileLines(base) {
		left[l]++
	}
	out := fileLines(theirs)
	have := map[string]bool{}
	for _, l := range out {
		have[l] = true
	}
	for _, l := range fileLines(mine) {
		if left[l] > 0 {
			left[l]--
			continue
		}
		for from, to := range renamed {
			l = strings.ReplaceAll(l, "[["+from+"]]", "[["+to+"]]")
		}
		if strings.TrimSpace(l) == "" || have[l] {
			continue
		}
		out = append(out, l)
		have[l] = true
	}
	if len(out) == 0 {
		return ""
	}
	return strings.Join(out, "\n") + "\n"
}

func conflictID(path, theirs, mine string) string {
	sum := sha256.Sum256([]byte(path + "\x00" + theirs + "\x00" + mine))
	return hex.EncodeToString(sum[:])[:12]
}

// concurrentDispute is the dated section a dispute answer adds to the hub's text: this writer's title, when it
// differs, and body.
func concurrentDispute(theirs, mine string, now time.Time) string {
	tfm, _, _ := parseFrontmatter(theirs)
	mfm, body, ok := parseFrontmatter(mine)
	if !ok {
		body = mine
	}
	text := "## Dispute\n\n" + now.Format("2006-01-02") + ": this note was edited twice at the same time. The other edit reads:\n\n"
	if t := strings.TrimSpace(str(mfm["title"])); t != "" && t != strings.TrimSpace(str(tfm["title"])) {
		text += "Title: " + t + "\n\n"
	}
	return text + strings.TrimSpace(body)
}

// sameNote: both texts carry one frontmatter id, so they are two versions of one note, not two notes.
func sameNote(a, b string) bool {
	afm, _, _ := parseFrontmatter(a)
	bfm, _, _ := parseFrontmatter(b)
	id := strings.TrimSpace(str(afm["id"]))
	return id != "" && id == strings.TrimSpace(str(bfm["id"]))
}

// freeName adds -2, -3 … before rel's extension until no file in dir has the name, as a new note gets when its
// name is taken at write time (uniqueRel).
func freeName(dir, rel string) string {
	ext := filepath.Ext(rel)
	base := strings.TrimSuffix(rel, ext)
	for i := 2; ; i++ {
		cand := fmt.Sprintf("%s-%d%s", base, i, ext)
		if _, err := os.Stat(filepath.Join(dir, filepath.FromSlash(cand))); os.IsNotExist(err) {
			return cand
		}
	}
}

// settle finishes a cherry-pick that stopped on conflicts in dir, one of ctx's own worktrees, without discarding
// either side's text:
//   - a HUB.md append file both sides only added lines to keeps the hub's lines and gets this writer's after them
//     (no .gitattributes merge=union: a host does not apply it when it merges a request);
//   - two notes filed under one name (both sides added the file, with different ids) both stay: the hub's keeps
//     the name and this writer's gets the next free one, as it would have had the hub's note arrived first;
//   - any other file waits for the person's answer. With an answer recorded for exactly these two texts, top
//     writes this writer's text, theirs keeps the hub's, and dispute keeps the hub's and adds this writer's as a
//     dated Dispute section.
//
// It returns the questions still open, recorded for ctx status, with nothing staged for the caller to commit; or
// nil with every path staged and one line per file saying what was done.
func settle(h Hub, dir string, now time.Time) (*asking, []string, error) {
	pick, err := gitCmd(dir, "rev-parse", "--verify", "--quiet", "CHERRY_PICK_HEAD")
	if err != nil || pick == "" {
		return nil, nil, fmt.Errorf("%s is not stopped in a cherry-pick", dir)
	}
	stages, err := unmergedPaths(dir)
	if err != nil {
		return nil, nil, err
	}
	blob := func(id string) string {
		if id == "" {
			return ""
		}
		s, _ := gitText(dir, "cat-file", "blob", id)
		return s
	}
	appends := appendFiles(dir, "HEAD", pick)
	w := loadWaits(h.Name)
	var paths, appended, renamed []string
	for p := range stages {
		paths = append(paths, p)
	}
	sort.Strings(paths)
	answered := map[string]string{}
	ask := &asking{Hub: h.Name, Commit: pick[:7]}
	for _, p := range paths {
		st := stages[p]
		both := st[2] != "" && st[3] != ""
		switch {
		case appends[p] && both && onlyAdds(blob(st[1]), blob(st[3])):
			appended = append(appended, p)
		case both && st[1] == "" && !appends[p] && p != "HUB.md" && strings.HasSuffix(p, ".md") && !sameNote(blob(st[2]), blob(st[3])):
			renamed = append(renamed, p)
		default:
			k := conflict{ID: conflictID(p, st[2], st[3]), Note: p, Theirs: withoutHidden(blob(st[2])), Mine: blob(st[3]), Answers: []string{"top", "theirs"}}
			if both && p != "HUB.md" && strings.HasPrefix(k.Theirs, "---\n") {
				k.Answers = append(k.Answers, "dispute")
			}
			if a := w.Answers[k.ID]; slices.Contains(k.Answers, a) {
				answered[p] = a
				continue
			}
			k.TheirsBy, _ = gitCmd(dir, "log", "-1", "--format=%an, %ad", "--date=short", "HEAD", "--", p)
			ask.Conflicts = append(ask.Conflicts, k)
		}
	}
	if len(ask.Conflicts) > 0 {
		ask.Subject, _ = gitCmd(dir, "log", "-1", "--format=%s", pick)
		w.Commits[pick] = waitRecord{Reason: "asks", Conflicts: ask.Conflicts}
		return ask, nil, saveWaits(h.Name, w)
	}

	var did []string
	stage := func(rel, content string) error {
		full := filepath.Join(dir, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(full), 0o755); err != nil {
			return err
		}
		if err := os.WriteFile(full, []byte(content), 0o644); err != nil {
			return err
		}
		if out, err := gitCmd(dir, "add", "--", rel); err != nil {
			return fmt.Errorf("git add %s: %s", rel, out)
		}
		return nil
	}
	links := map[string]string{}
	for _, p := range renamed {
		to := freeName(dir, p)
		if err := stage(p, blob(stages[p][2])); err != nil {
			return nil, nil, err
		}
		if err := stage(to, blob(stages[p][3])); err != nil {
			return nil, nil, err
		}
		links[strings.TrimSuffix(filepath.Base(p), ".md")] = strings.TrimSuffix(filepath.Base(to), ".md")
		did = append(did, fmt.Sprintf("%s: the hub got a note of that name meanwhile; yours is filed as %s", p, to))
	}
	for _, p := range paths {
		a, ok := answered[p]
		if !ok {
			continue
		}
		st := stages[p]
		content, gone, how := blob(st[3]), st[3] == "", "your text is on top of the hub's"
		switch a {
		case "theirs":
			content, gone, how = blob(st[2]), st[2] == "", "the hub's text is kept and yours is dropped"
		case "dispute":
			gone, how = false, "the hub's text is kept and yours is added as a dispute"
			if content, err = editNote(blob(st[2]), map[string]any{"status": "disputed"}, concurrentDispute(blob(st[2]), blob(st[3]), now)); err != nil {
				return nil, nil, fmt.Errorf("%s: %w", p, err)
			}
		}
		if gone {
			if out, err := gitCmd(dir, "rm", "-q", "-f", "--", p); err != nil {
				return nil, nil, fmt.Errorf("git rm %s: %s", p, out)
			}
		} else if err := stage(p, content); err != nil {
			return nil, nil, err
		}
		did = append(did, p+": "+how)
	}
	// A renamed note's line in an append file names the old file even where git merged that file cleanly, so
	// every append file the commit adds to is settled again, not only the conflicted ones.
	touched := appended
	if len(links) > 0 {
		touched = nil
		for f := range appends {
			touched = append(touched, f)
		}
		sort.Strings(touched)
	}
	for _, f := range touched {
		base, _ := gitText(dir, "show", pick+"^:"+f)
		mine, err := gitText(dir, "show", pick+":"+f)
		if err != nil || mine == base || !onlyAdds(base, mine) {
			continue
		}
		theirs, _ := gitText(dir, "show", "HEAD:"+f)
		if err := stage(f, mergeAppend(base, theirs, mine, links)); err != nil {
			return nil, nil, err
		}
		if slices.Contains(appended, f) {
			did = append(did, f+": the hub's lines are kept and yours follow them")
		}
	}
	if left, err := unmergedPaths(dir); err != nil || len(left) > 0 {
		return nil, nil, fmt.Errorf("could not settle every conflict in %s", dir)
	}
	delete(w.Commits, pick)
	return nil, did, saveWaits(h.Name, w)
}
