package main

import (
	"bufio"
	"database/sql"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// multiFlag collects a repeated string flag.
type multiFlag []string

func (m *multiFlag) String() string     { return strings.Join(*m, ",") }
func (m *multiFlag) Set(s string) error { *m = append(*m, s); return nil }

// scanInput is one piece of text to check, with the allows and widen confirmation that cover it.
type scanInput struct {
	Where     string
	Text      string
	Allowed   map[string]bool // fingerprints the user allowed
	Confirmed bool            // a confirmed widen: the origin check does not apply
	Values    []string        // for a commit's added lines: the decoded frontmatter of the note they belong to

	// The rest is what the origin check alone reads, besides Text.
	Path  string              // the file's path in the hub, "" for a commit message
	Whole string              // for a commit's added lines: the whole file they belong to
	Old   string              // the file before the commit, "" when it is new; for a merge, every version it brings together
	Names []string            // for a message or an append file: noteNames of the notes in the same commit
	Gens  map[string][]string // for a push: the generations each note id has in the commits it sends
}

// file is the whole file the input stands for, or the message.
func (in scanInput) file() string {
	if in.Whole != "" {
		return in.Whole
	}
	return in.Text
}

// addsPrivate runs the private-origin check on the input.
func (in scanInput) addsPrivate(db *sql.DB) bool {
	if len(in.Names) > 0 {
		return addsPrivate(db, "", withoutNames(addedText(in.Old, in.file()), in.Names), nil)
	}
	return addsPrivate(db, in.Old, in.file(), in.Gens)
}

// nameNotes gives one commit's message and append files the names of its notes, which they repeat. appends holds
// the paths of the hub's append files.
func nameNotes(commit []scanInput, appends map[string]bool) {
	repeats := func(in scanInput) bool { return in.Path == "" || appends[in.Path] }
	var names []string
	for _, in := range commit {
		if !repeats(in) && strings.HasSuffix(in.Path, ".md") {
			names = append(names, noteNames(in.Path, in.file())...)
		}
	}
	for i := range commit {
		if repeats(commit[i]) {
			commit[i].Names = names
		}
	}
}

// scanOut is where ctx scan prints its JSON; tests capture it.
var scanOut io.Writer = os.Stdout

// runScan checks every input against st and, when db is given, the private-origin rule; allowed fingerprints are
// dropped. An error means a check could not run.
func runScan(st scanTarget, db *sql.DB, ins []scanInput) ([]Hit, error) {
	var out []Hit
	for _, in := range ins {
		hits, err := st.scan(in.Where, in.Text)
		if err != nil {
			return nil, err
		}
		have := map[string]bool{}
		for _, h := range hits {
			have[h.Fingerprint] = true
		}
		for _, h := range hiddenHits(in.Where, "", in.Values) {
			if !have[h.Fingerprint] {
				hits = append(hits, h)
			}
		}
		if db != nil && st.Hub.Visibility == "team" && !in.Confirmed {
			if in.addsPrivate(db) {
				hits = append(hits, Hit{Check: "origin", Rule: "private-origin", Where: in.Where,
					Excerpt: "text copied from a private hub", Fingerprint: hitFingerprint("private-origin", in.Where)})
			}
		}
		for _, h := range hits {
			if !in.Allowed[h.Fingerprint] {
				out = append(out, h)
			}
		}
	}
	return out, nil
}

// scanCommand is `ctx scan --hub H (--range DIR | FILE…) [--text F]… [--plan P] [--manifest M]`: exit 0 clean,
// 1 with hits (JSON on stdout), 2 when a check could not run (the caller refuses: fail closed). With --since it is
// `ctx scan --range DIR --since COMMIT`, the check a hub's host runs (scanSince), with the same exit codes.
func scanCommand(args []string, indexFlag string) (int, error) {
	fs := flag.NewFlagSet("scan", flag.ContinueOnError)
	hubName := fs.String("hub", "", "")
	rangeDir := fs.String("range", "", "")
	plan := fs.String("plan", "", "")
	manifest := fs.String("manifest", "", "")
	since := fs.String("since", "", "")
	var texts multiFlag
	fs.Var(&texts, "text", "")
	flagArgs, files := splitArgs(fs, args)
	if err := fs.Parse(flagArgs); err != nil {
		return 2, err
	}
	given := map[string]bool{}
	fs.Visit(func(f *flag.Flag) { given[f.Name] = true })
	if given["since"] {
		if len(given) != 2 || *rangeDir == "" || len(files) > 0 {
			return 2, fmt.Errorf("usage: ctx scan --range DIR --since COMMIT (it reads no hub list, so it takes no --hub and no files)")
		}
		return scanSince(*rangeDir, *since)
	}
	hubs := resolvedHubs()
	var target *Hub
	for i := range hubs {
		if hubs[i].Name == *hubName {
			target = &hubs[i]
		}
	}
	if target == nil {
		return 2, fmt.Errorf("no hub named %q", *hubName)
	}
	st := newScanTarget(*target, hubs, loadRegistryExtras().Block)
	allows, err := planAllows(*plan)
	if err != nil {
		return 2, err
	}
	confirmed, err := manifestConfirmed(*manifest)
	if err != nil {
		return 2, err
	}
	var ins []scanInput
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			return 2, err
		}
		rel := filepath.ToSlash(f)
		ins = append(ins, scanInput{Where: rel, Text: string(b), Allowed: allows, Confirmed: confirmed[rel], Path: rel, Old: fileAt(".", "HEAD", "./"+rel)})
	}
	for _, f := range texts {
		b, err := os.ReadFile(f)
		if err != nil {
			return 2, err
		}
		ins = append(ins, scanInput{Where: "text " + filepath.Base(f), Text: string(b), Allowed: allows})
	}
	nameNotes(ins, appendFiles(".", "HEAD"))
	if *rangeDir != "" {
		r, err := rangeInputs(*rangeDir, target.Branch)
		if err != nil {
			return 2, err
		}
		ins = append(ins, r...)
	}
	var db *sql.DB
	if target.Visibility == "team" {
		h, _, err := openFromFlag(indexFlag)
		if err != nil {
			return 2, fmt.Errorf("the origin check needs the index: %w", err)
		}
		defer h.Close()
		db = h.DB
	}
	hits, err := runScan(st, db, ins)
	if err != nil {
		return 2, err
	}
	if hits == nil {
		hits = []Hit{}
	}
	b, _ := json.Marshal(map[string]any{"hits": hits})
	fmt.Fprintln(scanOut, string(b))
	if len(hits) > 0 {
		return 1, nil
	}
	return 0, nil
}

// scanSince judges every commit in dir that commit since does not hold, as a push into a hub shared with a team. A
// hub's host runs it on a computer that has no hub list and no index, so it leaves out what only the writer's own
// computer knows: the block lists of their other hubs and the private-origin check. A since that names no commit
// here, such as the zeros a host sends for a new branch, judges every commit.
func scanSince(dir, since string) (int, error) {
	revs, span := "HEAD", "every commit"
	if since != "" && !strings.HasPrefix(since, "-") {
		if sha, err := gitText(dir, "rev-parse", "--verify", "--quiet", since+"^{commit}"); err == nil {
			revs, span = strings.TrimSpace(sha)+"..HEAD", "the commits since "+sha[:7]
		}
	}
	ins, err := commitInputs(dir, revs)
	if err != nil {
		return 2, err
	}
	st := newScanTarget(Hub{Path: dir, Visibility: "team", Format: "builtin:ctx-agent"}, nil, nil) // the format whose own block.yaml counts
	hits, err := runScan(st, nil, ins)
	if err != nil {
		return 2, err
	}
	if len(hits) == 0 {
		fmt.Fprintf(scanOut, "ctx scan: checked %s; nothing has to stay out of a shared hub\n", span)
		return 0, nil
	}
	fmt.Fprintf(scanOut, "ctx scan: checked %s; %s must stay out of a shared hub:\n\n", span, countOf(len(hits), "piece of text", "pieces of text"))
	for _, h := range hits {
		fmt.Fprintf(scanOut, "  %s\n    %s (%s): %s\n    fingerprint %s\n", h.Where, h.Check, h.Rule, h.Excerpt, h.Fingerprint)
	}
	fmt.Fprint(scanOut, `
Take the text out of the commit that adds it: a later commit that deletes it leaves it in the history.
Replace a secret that was pushed, because everyone who can read the hub could copy it.
If a piece is harmless, add this line to the message of its commit, and keep it when the request is squashed:
  Scan-Allowed: <fingerprint> — <why it is harmless>
`)
	return 1, nil
}

// planAllows reads the fingerprints a plan allows; a missing plan allows nothing.
func planAllows(path string) (map[string]bool, error) {
	out := map[string]bool{}
	if path == "" {
		return out, nil
	}
	b, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		return out, nil
	}
	if err != nil {
		return nil, err
	}
	var rows []PlanRow
	if err := json.Unmarshal(b, &rows); err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	for _, r := range rows {
		for _, a := range r.Allows {
			out[a.Fingerprint] = true
		}
	}
	return out, nil
}

// manifestConfirmed reads apply's manifest (path, row key, widen confirmed 0/1) into the confirmed paths.
func manifestConfirmed(path string) (map[string]bool, error) {
	out := map[string]bool{}
	if path == "" {
		return out, nil
	}
	f, err := os.Open(path)
	if os.IsNotExist(err) {
		return out, nil
	}
	if err != nil {
		return nil, err
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		parts := strings.Split(sc.Text(), "\t")
		if len(parts) == 3 && parts[2] == "1" {
			out[filepath.ToSlash(parts[0])] = true
		}
	}
	return out, sc.Err()
}

// fileAt is a file's text at a revision of the repository in dir, "" when it is not there or cannot be read: the
// origin check then judges the whole file as new.
func fileAt(dir, rev, path string) string {
	text, err := gitText(dir, "show", rev+":"+path)
	if err != nil {
		return ""
	}
	return text
}

// rangeInputs reads what a push would send: each commit in origin/<branch>..HEAD. Uncommitted files are not pushed;
// ctx-promote commit scans the files it stages.
func rangeInputs(dir, branch string) ([]scanInput, error) {
	return commitInputs(dir, "origin/"+branch+"..HEAD")
}

// commitInputs reads each commit of revs, its message and the lines it adds per file. A commit's own trailers carry
// its allows and widen confirmation, and the origin check finds a note's linked siblings by the note itself, so a
// retry after the session folder is gone still scans correctly.
//
// git log shows no change of a merge commit unless asked, so what a person typed to resolve a conflict would pass
// unread. -c compares the merge with all its parents at once. --diff-merges=remerge would not do: it shows a line the
// person only moved, a teammate's pushed one too, as added, leaves out a merge of three branches, and needs git 2.36.
func commitInputs(dir, revs string) ([]scanInput, error) {
	out, err := gitCmd(dir, "-c", "core.quotePath=false", "log", "--reverse", "--format=%x00%h%n%B%x01", "-p", "-c", "--combined-all-paths",
		"--unified=0", "--no-color", "--no-ext-diff", revs)
	if err != nil {
		return nil, fmt.Errorf("git log %s: %v: %s", revs, err, out)
	}
	var ins []scanInput
	gens := map[string][]string{}
	for _, chunk := range strings.Split(out, "\x00")[1:] {
		end := strings.Index(chunk, "\x01")
		nl := strings.Index(chunk, "\n")
		if end < 0 || nl < 0 || nl > end {
			continue
		}
		sha, msg := chunk[:nl], chunk[nl+1:end]
		ca, widened := trailerAllows(msg)
		first := len(ins)
		ins = append(ins, scanInput{Where: "commit " + sha + " message", Text: msg, Allowed: ca, Confirmed: widened})
		added := addedLines(chunk[end+1:])
		for _, p := range sortedKeys(added) {
			in := scanInput{Where: "commit " + sha + " " + p, Text: added[p].Lines, Allowed: ca, Confirmed: widened, Path: p, Gens: gens}
			if strings.HasSuffix(p, ".md") {
				in.Whole = fileAt(dir, sha, p)
				var old []string
				for i, from := range added[p].From {
					if from != "" {
						old = append(old, fileAt(dir, fmt.Sprintf("%s^%d", sha, i+1), from))
					}
				}
				in.Old = strings.Join(old, "\n")
				// Added lines alone are not a note, so an escape that hides a character in a title reads as plain text.
				if strings.Contains(in.Text, `\`) {
					in.Values = frontmatterValues(in.Whole)
				}
			}
			fm, _, _ := parseFrontmatter(in.Whole)
			if gen, _, ok := parseCopyStamp(str(fm["copy"])); ok {
				gens[str(fm["id"])] = appendUnique(gens[str(fm["id"])], gen)
			}
			ins = append(ins, in)
		}
		nameNotes(ins[first:], appendFiles(dir, sha))
	}
	return ins, nil
}

// fileAdds is what one commit adds to one file.
type fileAdds struct {
	Lines string
	From  []string // the file's path in each parent, which a rename changes; "" where the parent lacks the file
}

// addedLines maps each file in a diff to the lines it adds. A merge's diff has a column for each parent, and a line
// is the merge's own when every column marks it: the others came from a parent, whose own commit is judged or is on
// the hub already. Only the lines before a file's first hunk are headers: a removed or added line of text can start
// with "--" or "++" too.
func addedLines(diff string) map[string]fileAdds {
	out := map[string]fileAdds{}
	header := false
	name := func(l, side string) string { // git ends a name that holds a space with a tab
		n := strings.TrimSuffix(l[len("+++ "):], "\t")
		if n == "/dev/null" {
			return ""
		}
		return strings.TrimPrefix(n, side)
	}
	cur, from, mark := "", []string(nil), ""
	for _, l := range strings.Split(diff, "\n") {
		switch {
		case strings.HasPrefix(l, "diff --git "), strings.HasPrefix(l, "diff --combined "):
			header, cur, from = true, "", nil
		case strings.HasPrefix(l, "@@"): // one @ more than there are parents
			at, _, _ := strings.Cut(l, " ")
			header, mark = false, strings.Repeat("+", len(at)-1)
		case header && strings.HasPrefix(l, "--- "):
			from = append(from, name(l, "a/"))
		case header && strings.HasPrefix(l, "+++ "):
			cur = name(l, "b/")
		case !header && strings.HasPrefix(l, mark) && cur != "":
			f := out[cur]
			f.From, f.Lines = from, f.Lines+l[len(mark):]+"\n"
			out[cur] = f
		}
	}
	return out
}

// trailerAllows reads a commit's Scan-Allowed fingerprints and whether it carries a confirmed widen.
func trailerAllows(msg string) (map[string]bool, bool) {
	allows := map[string]bool{}
	widened := false
	for _, l := range strings.Split(msg, "\n") {
		l = strings.TrimSpace(l)
		if v, ok := strings.CutPrefix(l, "Scan-Allowed:"); ok {
			if f := strings.Fields(v); len(f) > 0 {
				allows[f[0]] = true
			}
		}
		if l == widenTrailer {
			widened = true
		}
	}
	return allows, widened
}

func sortedKeys[V any](m map[string]V) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}
