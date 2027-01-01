package main

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"sort"
	"strings"
	"unicode/utf8"

	"github.com/bmatcuk/doublestar/v4"
)

const (
	// learnNoteLimit is the most characters a learned note holds, title and body together.
	learnNoteLimit = 600
	// learnMaxProposals is the most one run proposes. None is a valid result.
	learnMaxProposals = 3
	// learnCodeFiles and learnCodeBytes bound the code fetched for the second agent, per proposal.
	learnCodeFiles = 8
	learnCodeBytes = 60000
)

// learnProposal is one note the reading agent proposes, as the session writes it down for checking.
type learnProposal struct {
	Key       string   `json:"key"`
	Op        string   `json:"op"`               // new | update | supersede | dispute
	Target    string   `json:"target,omitempty"` // the hub note an update, supersede or dispute is about
	Hub       string   `json:"hub,omitempty"`
	Title     string   `json:"title"`
	Check     string   `json:"check"`
	Applies   string   `json:"applies"`
	Not       string   `json:"not"`
	AppliesTo []string `json:"applies_to"`
	Sources   []string `json:"sources"`          // merged requests by their bundle id, such as M2
	Repair    string   `json:"repair,omitempty"` // a repair the script found, such as R1
}

// learnChecked is a proposal that passed, ready for the list: its note text, and where the second agent finds
// the code it is about.
type learnChecked struct {
	Key     string         `json:"key"`
	Op      string         `json:"op"`
	Target  string         `json:"target,omitempty"`
	Hub     string         `json:"hub,omitempty"`
	Title   string         `json:"title"`
	Body    string         `json:"body"`
	Fields  map[string]any `json:"fields"`
	From    string         `json:"from"` // checks when a script-found repair backs it, else comments
	CodeDir string         `json:"code_dir"`
}

// body is the note's text. A dispute is one statement of what the code shows, added under the note it disputes.
func (p learnProposal) body() string {
	if p.Op == "dispute" {
		return strings.TrimSpace(p.Check)
	}
	return fmt.Sprintf("**Check:** %s\n\n**Applies when:** %s\n\n**Does not apply when:** %s",
		strings.TrimSpace(p.Check), strings.TrimSpace(p.Applies), strings.TrimSpace(p.Not))
}

var appliesToRe = regexp.MustCompile(`^path:([^/]+)//(.+)$`)

// learnKeyRe keeps a learned row's key apart from the numbered rows of a session review in the same folder.
var learnKeyRe = regexp.MustCompile(`^learn-[a-z0-9-]{1,40}$`)

// tooWide are globs that match every file: a note that applies everywhere is shown on every edit.
func tooWide(glob string) bool {
	return strings.Trim(glob, "*/.") == "" || glob == "**/*.*"
}

// learnTarget is the hub note a proposal changes, as the index holds it.
type learnTarget struct {
	Title, Body string
	AppliesTo   []string
	Sources     []string
}

// targetNote reads the note a proposal changes and says why it cannot be one. A learning run reads and changes
// team notes only, so a private note is refused like a key no hub holds.
func targetNote(db *sql.DB, key string) (learnTarget, string) {
	var t learnTarget
	var paths, sources, visibility string
	if err := db.QueryRow(`SELECT title, COALESCE(body,''), COALESCE(applies_to,'[]'), COALESCE(sources,'[]'), COALESCE(visibility,'') FROM entries WHERE key = ?`, key).
		Scan(&t.Title, &t.Body, &paths, &sources, &visibility); err != nil {
		return t, "its target " + key + " is no note in a hub"
	}
	if visibility != "team" {
		return t, "its target " + key + " is a private note, and a learning run changes team notes only"
	}
	json.Unmarshal([]byte(paths), &t.AppliesTo)
	json.Unmarshal([]byte(sources), &t.Sources)
	return t, ""
}

// union is a then b, each value once.
func union(a, b []string) []string {
	return dedupe(append(append([]string{}, a...), b...))
}

// learnCheck holds each proposal to the rules a learned note must meet, with no model's judgment in it. It
// prints one line per proposal and fails when any is refused, so the session cannot list a refused note.
func learnCheck(file, indexFlag string) error {
	ix, dir, err := loadLearnIndex()
	if err != nil {
		return err
	}
	if file == "" {
		file = filepath.Join(dir, "proposals.json")
	}
	var props []learnProposal
	if err := readJSONFile(file, &props); err != nil {
		return err
	}
	var people []string
	readJSONFile(filepath.Join(dir, "private", "names.json"), &people)
	requests := map[string]learnIndexReq{}
	for _, r := range ix.Requests {
		requests[r.ID] = r
	}
	repairs := map[string]learnRepair{}
	for _, r := range ix.Repairs {
		repairs[r.ID] = r
	}

	var db *sql.DB
	for _, p := range props {
		if p.Op != "new" && p.Target != "" && db == nil {
			h, _, err := openFromFlag(indexFlag)
			if err != nil {
				return fmt.Errorf("%s names a hub note, and the hubs' index could not be read: %w", p.Key, err)
			}
			defer h.Close()
			db = h.DB
		}
	}

	refused := 0
	var checked []learnChecked
	var items []PlaceItem
	keys := map[string]bool{}
	os.RemoveAll(filepath.Join(dir, "code"))
	for i, p := range props {
		if p.Key == "" {
			p.Key = fmt.Sprintf("learn-%d", i+1)
		}
		var target learnTarget
		var why []string
		if p.Op != "new" && p.Target != "" {
			var fault string
			if target, fault = targetNote(db, p.Target); fault != "" {
				why = append(why, fault)
			}
		}
		// An update rewrites its note whole. The note keeps the paths and sources it had, which nobody is asked
		// about: this run adds to them and takes none away.
		var own []string
		if p.Op == "update" {
			own = target.AppliesTo
			p.AppliesTo = union(own, p.AppliesTo)
		}
		why = append(why, proposalFaults(p, own, requests, repairs, people)...)
		if i >= learnMaxProposals {
			why = append(why, fmt.Sprintf("a run proposes at most %d notes: keep the ones with the most evidence", learnMaxProposals))
		}
		if keys[p.Key] {
			why = append(why, "its key repeats another proposal's")
		}
		keys[p.Key] = true
		if len(why) > 0 {
			refused++
			fmt.Fprintf(learnOut, "refused %s: %s\n", p.Key, strings.Join(why, "; "))
			continue
		}
		c := learnChecked{Key: p.Key, Op: p.Op, Target: p.Target, Hub: p.Hub, Title: strings.TrimSpace(p.Title), Body: p.body(), From: "comments"}
		var urls []string
		for _, id := range sourceIDs(p, repairs) {
			urls = append(urls, requests[id].URL)
		}
		if p.Repair != "" {
			c.From = "checks"
		}
		if p.Op == "update" {
			urls = union(target.Sources, urls)
		}
		c.Fields = map[string]any{"applies_to": p.AppliesTo, "sources": urls}
		if p.Op == "dispute" {
			// A dispute is appended to the note it disputes and sets none of its fields, so its text carries the link.
			c.Title, c.Fields = "Dispute of "+p.Target, map[string]any{}
			c.Body += "\n\nSource: " + strings.Join(urls, " ")
		}
		c.CodeDir = filepath.Join(dir, "code", p.Key)
		n, notes := fetchCode(c.CodeDir, p, requests, repairs)
		checked = append(checked, c)
		items = append(items, PlaceItem{Key: p.Key, Layer: "team", Title: c.Title, Summary: oneLine(p.Check, 200), Text: c.Body, Refs: p.AppliesTo, Origin: strings.Join(urls, " ")})
		fmt.Fprintf(learnOut, "ok %s: %d characters, from %s, %s; %s of code in %s\n", p.Key, noteLength(p), c.From,
			countOf(len(urls), "source", "sources"), countOf(n, "file", "files"), c.CodeDir)
		if p.Op == "update" {
			fmt.Fprintf(learnOut, "  %s\n", rewrites(p, target))
		}
		for _, note := range notes {
			fmt.Fprintf(learnOut, "  %s\n", note)
		}
	}
	if refused > 0 {
		return fmt.Errorf("%d of %d proposals refused: correct or drop them, then check again", refused, len(props))
	}
	b, _ := json.MarshalIndent(checked, "", " ")
	if err := os.WriteFile(filepath.Join(dir, "checked.json"), append(b, '\n'), 0o600); err != nil {
		return err
	}
	if len(checked) == 0 {
		fmt.Fprintln(learnOut, "no proposals: that is a valid result")
		return nil
	}
	b, _ = json.MarshalIndent(items, "", " ")
	return os.WriteFile(filepath.Join(filepath.Dir(dir), "items.json"), append(b, '\n'), 0o600)
}

// rewrites says what an update does to the note it changes: how much text the note holds now and would hold,
// and that its paths and sources stay. The person sees it before they confirm, beside the note as it reads now.
func rewrites(p learnProposal, t learnTarget) string {
	body := utf8.RuneCountInString(strings.TrimSpace(t.Body))
	s := fmt.Sprintf("rewrites [%s] %s: it holds %d characters now and would hold %d; it keeps its %s and %s",
		p.Target, t.Title, utf8.RuneCountInString(strings.TrimSpace(t.Title))+body, noteLength(p),
		countOf(len(t.AppliesTo), "path", "paths"), countOf(len(t.Sources), "source", "sources"))
	if body > learnHubNoteRunes {
		s += fmt.Sprintf("; the reading agent saw its first %d characters only", learnHubNoteRunes)
	}
	return s
}

func noteLength(p learnProposal) int {
	return utf8.RuneCountInString(strings.TrimSpace(p.Title)) + utf8.RuneCountInString(p.body())
}

// sourceIDs are the requests a proposal rests on: the ones it names, and the one its repair was found in.
func sourceIDs(p learnProposal, repairs map[string]learnRepair) []string {
	set := map[string]bool{}
	for _, s := range p.Sources {
		set[strings.TrimSpace(s)] = true
	}
	if r, ok := repairs[p.Repair]; ok {
		set[r.Request] = true
	}
	out := make([]string, 0, len(set))
	for id := range set {
		out = append(out, id)
	}
	sort.Slice(out, func(i, j int) bool { return len(out[i]) < len(out[j]) || len(out[i]) == len(out[j]) && out[i] < out[j] })
	return out
}

// proposalFaults is every rule a proposal breaks. own are the paths an update's note already has: they stay as
// they are, so the rules on a path's form and repo hold only the paths this run adds.
func proposalFaults(p learnProposal, own []string, requests map[string]learnIndexReq, repairs map[string]learnRepair, people []string) []string {
	var why []string
	switch p.Op {
	case "new":
		if p.Target != "" {
			why = append(why, "a new note names no target")
		}
	case "update", "supersede", "dispute":
		if p.Target == "" {
			why = append(why, p.Op+" needs target, the hub note's key")
		}
	default:
		why = append(why, "op must be new, update, supersede or dispute")
	}
	parts := map[string]string{"title": p.Title, "check": p.Check, "applies": p.Applies, "not": p.Not}
	if p.Op == "dispute" {
		parts = map[string]string{"check": p.Check}
	}
	for name, v := range parts {
		if strings.TrimSpace(v) == "" {
			why = append(why, "it has no "+name)
		}
	}
	sort.Strings(why)
	if !learnKeyRe.MatchString(p.Key) {
		why = append(why, "its key must be learn- and a few lower-case words, such as learn-catalogs")
	}
	if n := noteLength(p); n > learnNoteLimit {
		why = append(why, fmt.Sprintf("it is %d characters, over the %d a note may hold", n, learnNoteLimit))
	}

	ids := sourceIDs(p, repairs)
	for _, id := range ids {
		if _, ok := requests[id]; !ok {
			why = append(why, id+" is no collected request")
		}
	}
	if p.Repair != "" {
		if _, ok := repairs[p.Repair]; !ok {
			why = append(why, p.Repair+" is no repair the script found")
		}
	}
	_, repaired := repairs[p.Repair]
	switch {
	case p.Op == "dispute":
		if len(ids) == 0 {
			why = append(why, "a dispute names the merged request whose code disagrees")
		}
	case !repaired && len(ids) < 2:
		why = append(why, "a lesson needs two merged requests, or one repair the script found")
	}

	var files []learnFile
	repos := map[string]bool{}
	for _, id := range ids {
		files = append(files, requests[id].Files...)
		repos[requests[id].Repo] = true
	}
	if len(p.AppliesTo) == 0 {
		why = append(why, "it names no applies_to path")
	}
	kept := map[string]bool{}
	for _, ref := range own {
		kept[ref] = true
	}
	hit := false
	for _, ref := range p.AppliesTo {
		m := appliesToRe.FindStringSubmatch(ref)
		switch {
		case kept[ref]:
			if m == nil || !repos[m[1]] {
				continue
			}
			for _, f := range files {
				if ok, _ := doublestar.Match(m[2], f.Path); ok {
					hit = true
				}
			}
		case m == nil:
			why = append(why, fmt.Sprintf("applies_to %q is not path:<repo>//<glob>", ref))
		case !doublestar.ValidatePattern(m[2]):
			why = append(why, fmt.Sprintf("applies_to %q is no valid glob", ref))
		case tooWide(m[2]):
			why = append(why, fmt.Sprintf("applies_to %q matches every file", ref))
		case len(repos) > 0 && !repos[m[1]]:
			why = append(why, fmt.Sprintf("applies_to %q names a repo none of its sources is in", ref))
		default:
			for _, f := range files {
				if ok, _ := doublestar.Match(m[2], f.Path); ok {
					hit = true
				}
			}
		}
	}
	if len(p.AppliesTo) > 0 && len(files) > 0 && !hit {
		why = append(why, "no applies_to path matches a file its sources changed")
	}

	text := strings.Join([]string{p.Title, p.Check, p.Applies, p.Not}, "\n")
	if p.Op == "dispute" {
		text = p.Check
	}
	for _, n := range people {
		if namesPerson(text, n) {
			why = append(why, "it names a person: "+n)
		}
	}
	return why
}

// namesPerson reports a person's name in a note: a display name anywhere, a mention of a sign-in name, or a
// sign-in name of four characters or more standing as a word of its own. A shorter one is too often a word.
func namesPerson(text, name string) bool {
	if strings.Contains(name, " ") {
		return strings.Contains(strings.ToLower(text), strings.ToLower(name))
	}
	for _, m := range mentions(text) {
		if m == name {
			return true
		}
	}
	if len(name) < 4 {
		return false
	}
	for _, w := range strings.FieldsFunc(text, func(r rune) bool {
		return !(r == '-' || r == '_' || r == '.' || r >= '0' && r <= '9' || r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z')
	}) {
		if strings.Trim(w, ".-_") == name {
			return true
		}
	}
	return false
}

// learnRootFiles are where a project says how its checks run. The second agent is handed the ones that exist,
// so it can hold a command the note names against the project's own definition of it.
var learnRootFiles = []string{"Makefile", ".gitlab-ci.yml", "package.json", "pyproject.toml", "justfile", "Taskfile.yml", "tox.ini"}

var (
	// definedRe reads what a line of such a file defines: a make target, a pipeline job, a package.json script.
	definedRe = regexp.MustCompile(`^\s*(?:["']([^"']+)["']|([\w./-]+))\s*:`)
	// scriptRe reads the files of the project that a line runs, as in `$(PY) tools/check_units.py`.
	scriptRe = regexp.MustCompile(`[\w.-][\w./-]*\.(?:py|sh|bash|js|mjs|cjs|ts|rb|go|pl|php)\b`)
	wordRe   = regexp.MustCompile(`[A-Za-z0-9_.:/-]+`)
)

// scriptsRun lists the files that the checks named in text run, by their paths from the project's root. It reads
// the project's own definitions of those checks: each line that defines a name text holds, with the deeper lines
// under it. A pipeline job often runs a make target the text does not name, so what was found names more the
// second time round.
func scriptsRun(definitions []string, text string) []string {
	var out []string
	for range 2 {
		names := map[string]bool{}
		for _, w := range wordRe.FindAllString(text, -1) {
			names[strings.Trim(w, ".:/-")] = true
		}
		for _, d := range definitions {
			inside, depth := false, 0
			for _, line := range strings.Split(d, "\n") {
				indent := len(line) - len(strings.TrimLeft(line, " \t"))
				if indent == len(line) {
					continue
				}
				if !inside || indent <= depth {
					m := definedRe.FindStringSubmatch(line)
					inside, depth = m != nil && names[m[1]+m[2]], indent
				}
				if inside {
					for _, f := range scriptRe.FindAllString(line, -1) {
						out = append(out, strings.TrimPrefix(path.Clean("/"+f), "/"))
					}
					text += "\n" + line
				}
			}
		}
	}
	return dedupe(out)
}

// fetchCode saves the code a note is about as it stands on the branch its sources merged into: the files its
// paths name among those the sources changed, the files a repair changed, each project's check definitions, and
// the scripts that the checks the note names run. The second agent is handed the note and this code, and nothing
// a merged request said.
func fetchCode(dir string, p learnProposal, requests map[string]learnIndexReq, repairs map[string]learnRepair) (int, []string) {
	var globs []string
	for _, ref := range p.AppliesTo {
		if m := appliesToRe.FindStringSubmatch(ref); m != nil {
			globs = append(globs, m[2])
		}
	}
	n, size := 0, 0
	var notes []string
	seen := map[string]bool{}
	definitions := map[string][]string{} // by project
	// get saves one file and reports whether the count for one note is used up. Quiet is for the root files and
	// the scripts they run: they are fetched last and past the count, and one a project does not have is no news.
	get := func(r learnIndexReq, file string, quiet bool) bool {
		if seen[r.Project+"//"+file] {
			return false
		}
		seen[r.Project+"//"+file] = true
		if !quiet && n >= learnCodeFiles {
			notes = append(notes, fmt.Sprintf("more than %d files match; the rest were not fetched", learnCodeFiles))
			return true
		}
		proj := learnProject{Kind: r.Kind}
		proj.Host, proj.Path, _ = strings.Cut(r.Project, "/")
		b, err := hostFor(r.Kind).file(proj, file, r.Target)
		switch {
		case quiet && (err != nil || size+len(b) > learnCodeBytes):
		case err != nil:
			notes = append(notes, fmt.Sprintf("%s could not be fetched (%s)", file, err))
		case size+len(b) > learnCodeBytes:
			notes = append(notes, file+" was not fetched: the code is already large enough to judge by")
		default:
			dst := filepath.Join(dir, r.Repo, filepath.FromSlash(path.Clean("/"+file)))
			if os.MkdirAll(filepath.Dir(dst), 0o700) != nil || os.WriteFile(dst, b, 0o600) != nil {
				notes = append(notes, file+" could not be saved")
				break
			}
			n++
			size += len(b)
			if slices.Contains(learnRootFiles, file) {
				definitions[r.Project] = append(definitions[r.Project], string(b))
			}
		}
		return false
	}
	ids := sourceIDs(p, repairs)
	full := false
	for _, id := range ids {
		r := requests[id]
		for _, f := range r.Files {
			match := false
			for _, g := range globs {
				if ok, _ := doublestar.Match(g, f.Path); ok {
					match = true
				}
			}
			if match && f.Status != "removed" && !full {
				full = get(r, f.Path, false)
			}
		}
	}
	if rep, ok := repairs[p.Repair]; ok && !full {
		for _, f := range rep.Files {
			if !full {
				full = get(requests[rep.Request], f, false)
			}
		}
	}
	for _, id := range ids {
		for _, f := range learnRootFiles {
			get(requests[id], f, true)
		}
	}
	for _, id := range ids {
		scripts := scriptsRun(definitions[requests[id].Project], strings.Join([]string{p.Title, p.Check, p.Applies, p.Not, repairs[p.Repair].Check}, "\n"))
		for _, f := range scripts[:min(len(scripts), learnCodeFiles)] {
			get(requests[id], f, true)
		}
	}
	os.MkdirAll(dir, 0o700)
	return n, dedupe(notes)
}

// learnedRow reports whether a plan row files a note this session's learning run checked, and refuses one that
// no longer reads as checked: the length, the evidence and the no-names rules were held against that text only.
// While the run is open, which is from collect until done, it also refuses a row for a team hub that the check
// passed under no key: filed as a note a person wrote, it would skip those rules and the request that learned
// notes go through. team says the row's hub is one a team reads.
func learnedRow(sessionDir string, r PlanRow, c PlanCopy, team bool) (bool, error) {
	dir := filepath.Join(sessionDir, "learn")
	var checked []learnChecked
	open := readJSONFile(filepath.Join(dir, "checked.json"), &checked) == nil || fileExists(filepath.Join(dir, "index.json"))
	for _, k := range checked {
		if k.Key != r.Key {
			continue
		}
		var differs []string
		if r.Op != k.Op {
			differs = append(differs, "op")
		}
		if r.Target != k.Target {
			differs = append(differs, "target")
		}
		if strings.TrimSpace(c.Body) != k.Body {
			differs = append(differs, "body")
		}
		if k.Op != "dispute" {
			if strings.TrimSpace(c.Title) != k.Title {
				differs = append(differs, "title")
			}
			for _, f := range []string{"applies_to", "sources"} {
				want, _ := json.Marshal(k.Fields[f])
				got, _ := json.Marshal(c.Fields[f])
				if string(want) != string(got) {
					differs = append(differs, "fields."+f)
				}
			}
		}
		if len(differs) > 0 {
			return true, fmt.Errorf("row %s is a learned note, and what it files (%s) is not what ctx learn check passed: copy it from learn/checked.json, or change the proposal and run ctx learn check again",
				r.Key, strings.Join(differs, ", "))
		}
		return true, nil
	}
	if open && team {
		return false, fmt.Errorf("row %s is for team hub %s while a learning run is open in this session, and ctx learn check passed no note under that key: a learned note goes through ctx learn check, and a note of your own is filed once the run has ended (ctx learn done)",
			r.Key, c.Hub)
	}
	return false, nil
}
