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
	Accepted  []string        // for a commit message: titles in the commit whose widen the user confirmed
	Values    []string        // for a commit's added lines: the decoded frontmatter of the note they belong to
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
			if copyOrigin(db, withoutTitles(in.Text, in.Accepted)) {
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
// 1 with hits (JSON on stdout), 2 when a check could not run (the caller refuses: fail closed).
func scanCommand(args []string, indexFlag string) (int, error) {
	fs := flag.NewFlagSet("scan", flag.ContinueOnError)
	hubName := fs.String("hub", "", "")
	rangeDir := fs.String("range", "", "")
	plan := fs.String("plan", "", "")
	manifest := fs.String("manifest", "", "")
	var texts multiFlag
	fs.Var(&texts, "text", "")
	flagArgs, files := splitArgs(fs, args)
	if err := fs.Parse(flagArgs); err != nil {
		return 2, err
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
	var accepted []string
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			return 2, err
		}
		in := scanInput{Where: filepath.ToSlash(f), Text: string(b), Allowed: allows, Confirmed: confirmed[filepath.ToSlash(f)]}
		if fm, _, ok := parseFrontmatter(in.Text); ok && in.Confirmed {
			accepted = append(accepted, str(fm["title"]))
		}
		ins = append(ins, in)
	}
	for _, f := range texts {
		b, err := os.ReadFile(f)
		if err != nil {
			return 2, err
		}
		ins = append(ins, scanInput{Where: "text " + filepath.Base(f), Text: string(b), Allowed: allows, Accepted: accepted})
	}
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

// rangeInputs reads what a push would send: each commit in origin/<branch>..HEAD, its message and the lines it
// adds per file. Uncommitted files are not pushed; ctx-promote commit scans the files it stages. A commit's own
// trailers carry its allows and widen confirmation, so a retry after the session folder is gone still scans
// correctly.
func rangeInputs(dir, branch string) ([]scanInput, error) {
	out, err := gitCmd(dir, "log", "--reverse", "--format=%x00%h%n%B%x01", "-p", "--unified=0", "--no-color", "--no-ext-diff", "origin/"+branch+"..HEAD")
	if err != nil {
		return nil, fmt.Errorf("git log origin/%s..HEAD: %v: %s", branch, err, out)
	}
	var ins []scanInput
	for _, chunk := range strings.Split(out, "\x00")[1:] {
		end := strings.Index(chunk, "\x01")
		nl := strings.Index(chunk, "\n")
		if end < 0 || nl < 0 || nl > end {
			continue
		}
		sha, msg := chunk[:nl], chunk[nl+1:end]
		ca, widened := trailerAllows(msg)
		ins = append(ins, scanInput{Where: "commit " + sha + " message", Text: msg, Allowed: ca, Confirmed: widened})
		added := addedLines(chunk[end+1:])
		for _, p := range sortedKeys(added) {
			in := scanInput{Where: "commit " + sha + " " + p, Text: added[p], Allowed: ca, Confirmed: widened}
			// Added lines alone are not a note, so an escape that hides a character in a title reads as plain text.
			if strings.HasSuffix(p, ".md") && strings.Contains(added[p], `\`) {
				if note, err := gitText(dir, "show", sha+":"+p); err == nil {
					in.Values = frontmatterValues(note)
				}
			}
			ins = append(ins, in)
		}
	}
	return ins, nil
}

// addedLines maps each file in a unified diff to the lines it adds.
func addedLines(diff string) map[string]string {
	out := map[string]string{}
	cur := ""
	for _, l := range strings.Split(diff, "\n") {
		switch {
		case strings.HasPrefix(l, "+++ "):
			cur = strings.TrimPrefix(strings.TrimPrefix(l, "+++ "), "b/")
			if cur == "/dev/null" {
				cur = ""
			}
		case strings.HasPrefix(l, "+") && cur != "":
			out[cur] += l[1:] + "\n"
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

func sortedKeys(m map[string]string) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}
