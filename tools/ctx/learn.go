package main

import (
	"database/sql"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/bmatcuk/doublestar/v4"
)

// learnOut is where ctx learn prints; tests capture it.
var learnOut io.Writer = os.Stdout

// learnNow is the clock; tests fix it.
var learnNow = time.Now

const (
	// learnTokenLimit is the most the collected text may hold. A --limit above it is cut to it.
	learnTokenLimit = 150000
	// learnIndexTail is the tokens set aside for the index's account of what was left out: its heading and one
	// line of at most 120 bytes for each of the seven things leftOutWords counts.
	learnIndexTail = 400
	// learnFirstRunDays is how far back a project's first run reads.
	learnFirstRunDays = 30
	// learnMaxRequests is the most merged requests one run reads from one project; the rest wait for the next run.
	learnMaxRequests = 40
	// learnHubNoteRunes is how much of one hub note's text the reading agent is handed.
	learnHubNoteRunes = 1500
)

// learnTokens is an upper estimate of s in model tokens: three bytes a token, where code and prose run nearer
// four. The limit is a promise about what a model is handed, so the estimate errs high.
func learnTokens(s string) int { return (len(s) + 2) / 3 }

type learnProject struct {
	Kind string `json:"kind"` // github | gitlab
	Host string `json:"host"`
	Path string `json:"path"` // owner/repo, or group/subgroup/project
}

func (p learnProject) Name() string { return p.Host + "/" + p.Path }

// Repo is the name applies_to gives the project: its last path segment, as ctx names a checkout.
func (p learnProject) Repo() string { return p.Path[strings.LastIndex(p.Path, "/")+1:] }

type learnComment struct {
	Who    string
	Name   string // a display name, where the host gives one
	Bot    bool
	System bool // written by the host itself, such as "added 2 commits"
	Path   string
	Body   string
}

type learnFile struct {
	Path   string `json:"path"`
	Status string `json:"status"` // added | modified | removed | renamed
	Patch  string `json:"-"`
}

type learnRun struct {
	Check  string
	SHA    string // the request's commit the check ran for
	Result string // pass | fail | other
	At     time.Time
}

type learnCommit struct {
	SHA, Title string
}

type learnRequest struct {
	Project     learnProject
	Number      int
	URL         string
	Title       string
	Description string
	Author      string
	MergedAt    time.Time
	Head        string
	Target      string // the branch it merged into
	Commits     []learnCommit
	Comments    []learnComment
	Files       []learnFile
	Runs        []learnRun
	People      []string // every other name the host gave with it, such as commit authors
	Unread      []string // what could not be read, in plain words
}

// learnHost reads one kind of host through the person's own sign-in.
type learnHost interface {
	// merged lists requests merged at or after since, oldest first.
	merged(p learnProject, since time.Time) ([]learnRequest, error)
	// fill reads a request's comments, commits, final changes and check results.
	fill(r *learnRequest) error
	// changed lists the files that differ between two commits.
	changed(p learnProject, from, to string) ([]learnFile, error)
	// file reads one file as it stands on a branch.
	file(p learnProject, path, ref string) ([]byte, error)
}

func hostFor(kind string) learnHost {
	if kind == "gitlab" {
		return gitlabHost{}
	}
	return githubHost{}
}

// parseProject reads a project as a person names it: an address, host/path, or kind:host/path. The kind is read
// from the host's name unless given, since a company's own GitLab or GitHub answers under any name.
func parseProject(s string) (learnProject, error) {
	orig := s
	kind := ""
	for _, k := range []string{"github", "gitlab"} {
		if strings.HasPrefix(s, k+":") && !strings.HasPrefix(s, k+"://") {
			kind, s = k, s[len(k)+1:]
		}
	}
	if i := strings.Index(s, "://"); i >= 0 {
		s = s[i+3:]
	}
	if i := strings.Index(s, "@"); i >= 0 && !strings.Contains(s[:i], "/") {
		s = strings.Replace(s[i+1:], ":", "/", 1) // git@host:path
	}
	s = strings.TrimSuffix(strings.Trim(s, "/"), ".git")
	host, path, ok := strings.Cut(s, "/")
	if !ok || !strings.Contains(host, ".") && !strings.Contains(host, ":") || !strings.Contains(path, "/") {
		return learnProject{}, fmt.Errorf("%q names no project: give host/owner/name, such as gitlab.example.com/orbit/api", orig)
	}
	if i := strings.Index(path, "/-/"); i >= 0 {
		path = path[:i]
	}
	if kind == "" {
		switch {
		case strings.Contains(host, "github"):
			kind = "github"
		case strings.Contains(host, "gitlab"):
			kind = "gitlab"
		default:
			return learnProject{}, fmt.Errorf("%q: is %s a GitLab or a GitHub? Say gitlab:%s or github:%s", orig, host, s, s)
		}
	}
	if kind == "github" && strings.Count(path, "/") != 1 {
		return learnProject{}, fmt.Errorf("%q names no GitHub repository: give %s/owner/name", orig, host)
	}
	return learnProject{Kind: kind, Host: host, Path: path}, nil
}

// learnMark is how far a project has been read: every request merged up to Through, and those in At that merged
// in that same second.
type learnMark struct {
	Kind    string    `json:"kind"`
	Through time.Time `json:"through"`
	At      []int     `json:"at,omitempty"`
}

type learnState struct {
	Projects map[string]learnMark `json:"projects"`
}

func learnStatePath() string { return filepath.Join(localCtxDir(), "learn", "state.json") }

func loadLearnState() learnState {
	s := learnState{}
	readJSONFile(learnStatePath(), &s)
	if s.Projects == nil {
		s.Projects = map[string]learnMark{}
	}
	return s
}

func saveLearnState(s learnState) error {
	if err := os.MkdirAll(filepath.Dir(learnStatePath()), 0o700); err != nil {
		return err
	}
	b, _ := json.MarshalIndent(s, "", "  ")
	return os.WriteFile(learnStatePath(), append(b, '\n'), 0o600)
}

// learnDir is this session's folder for a learning run. It holds merged requests' own text until ctx learn done.
func learnDir() (string, error) {
	d, err := pendingDir(placeSession())
	if err != nil {
		return "", err
	}
	d = filepath.Join(d, "learn")
	return d, os.MkdirAll(d, 0o700)
}

// learnIndex is what the later steps read back: it holds no text a merged request's people wrote except titles.
type learnIndex struct {
	Created  string               `json:"created"`
	Tokens   int                  `json:"tokens"`
	Limit    int                  `json:"limit"`
	Projects []learnIndexProj     `json:"projects"`
	Requests []learnIndexReq      `json:"requests"`
	Repairs  []learnRepair        `json:"repairs"`
	LeftOut  map[string]int       `json:"counts"`
	Unread   []string             `json:"unread,omitempty"`
	Notes    []string             `json:"notes,omitempty"`
	Marks    map[string]learnMark `json:"marks"`
}

type learnIndexProj struct {
	learnProject
	Since string `json:"since"`
	Read  int    `json:"read"`
	Left  int    `json:"left"` // merged requests kept for the next run
}

type learnIndexReq struct {
	ID      string      `json:"id"`
	Project string      `json:"project"`
	Repo    string      `json:"repo"`
	Kind    string      `json:"kind"`
	Target  string      `json:"target"`
	URL     string      `json:"url"`
	Files   []learnFile `json:"files"`
	Repair  string      `json:"repair,omitempty"`
}

func loadLearnIndex() (learnIndex, string, error) {
	dir, err := learnDir()
	if err != nil {
		return learnIndex{}, "", err
	}
	var ix learnIndex
	if err := readJSONFile(filepath.Join(dir, "index.json"), &ix); err != nil {
		return ix, dir, fmt.Errorf("no collected requests in this session: run ctx learn collect first")
	}
	return ix, dir, nil
}

func learnCommand(args []string, indexFlag string) error {
	usage := "usage: ctx learn projects | collect [--since DATE] [--limit TOKENS] [--check-path GLOB]... <project>... | notes | check [proposals.json] | done | session [--transcript FILE]"
	if len(args) == 0 {
		return fmt.Errorf("%s", usage)
	}
	switch args[0] {
	case "collect":
		fs := flag.NewFlagSet("learn collect", flag.ContinueOnError)
		since := fs.String("since", "", "")
		limit := fs.Int("limit", learnTokenLimit, "")
		var checks listFlag
		fs.Var(&checks, "check-path", "")
		flagArgs, pos := splitArgs(fs, args[1:])
		if err := fs.Parse(flagArgs); err != nil {
			return err
		}
		return learnCollect(pos, *since, *limit, checks)
	case "check":
		file := ""
		if len(args) > 1 {
			file = args[1]
		}
		return learnCheck(file, indexFlag)
	case "projects":
		return learnProjects()
	case "notes":
		return learnNotes(indexFlag)
	case "done":
		return learnDone()
	case "session":
		fs := flag.NewFlagSet("learn session", flag.ContinueOnError)
		transcript := fs.String("transcript", "", "")
		var checks listFlag
		fs.Var(&checks, "check-path", "")
		if err := fs.Parse(args[1:]); err != nil {
			return err
		}
		return learnSession(*transcript, checks)
	}
	return fmt.Errorf("unknown learn command %q\n%s", args[0], usage)
}

// learnCollect reads each project's requests merged since its last run and writes them, cut to the token limit,
// where the reading agent finds them. It prints counts only: what a merged request says is data for that agent,
// which can write nothing, and never reaches the session that can.
func learnCollect(names []string, sinceFlag string, limit int, checkPaths []string) error {
	if len(names) == 0 {
		return fmt.Errorf("name at least one project, such as gitlab.example.com/orbit/api")
	}
	if limit <= 0 || limit > learnTokenLimit {
		limit = learnTokenLimit
	}
	var since time.Time
	if sinceFlag != "" {
		t, err := time.Parse("2006-01-02", sinceFlag)
		if err != nil {
			return fmt.Errorf("--since takes a date such as 2026-11-30")
		}
		since = t
	}
	var projects []learnProject
	seen := map[string]bool{}
	for _, n := range names {
		p, err := parseProject(n)
		if err != nil {
			return err
		}
		if !seen[p.Name()] {
			seen[p.Name()] = true
			projects = append(projects, p)
		}
	}
	dir, err := learnDir()
	if err != nil {
		return err
	}
	for _, sub := range []string{"bundle", "private", "code"} {
		os.RemoveAll(filepath.Join(dir, sub))
	}
	os.Remove(filepath.Join(dir, "index.json"))
	if err := os.MkdirAll(filepath.Join(dir, "bundle"), 0o700); err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Join(dir, "private"), 0o700); err != nil {
		return err
	}

	state := loadLearnState()
	now := learnNow().UTC()
	ix := learnIndex{Created: now.Format(time.RFC3339), Limit: limit, LeftOut: map[string]int{}, Marks: map[string]learnMark{}}
	people := map[string]bool{}
	var all []*learnRequest
	for _, p := range projects {
		host := hostFor(p.Kind)
		mark := state.Projects[p.Name()]
		mark.Kind = p.Kind
		from := mark.Through
		switch {
		case !since.IsZero():
			from, mark = since, learnMark{Kind: p.Kind}
		case from.IsZero():
			from = now.AddDate(0, 0, -learnFirstRunDays)
		}
		ip := learnIndexProj{learnProject: p, Since: from.Format("2006-01-02")}
		list, err := host.merged(p, from)
		if err != nil {
			ix.Unread = append(ix.Unread, fmt.Sprintf("%s could not be read (%s); nothing was collected from it", p.Name(), err))
			ix.Projects = append(ix.Projects, ip)
			continue
		}
		var fresh []learnRequest
		for _, r := range list {
			if r.MergedAt.Equal(mark.Through) && containsInt(mark.At, r.Number) {
				continue
			}
			fresh = append(fresh, r)
		}
		if len(fresh) > learnMaxRequests {
			ip.Left = len(fresh) - learnMaxRequests
			ix.LeftOut["requests_over_count"] += ip.Left
			fresh = fresh[:learnMaxRequests]
		}
		for i := range fresh {
			r := &fresh[i]
			if err := host.fill(r); err != nil {
				r.Unread = append(r.Unread, err.Error())
			}
			all = append(all, r)
		}
		ix.Marks[p.Name()] = mark
		ix.Projects = append(ix.Projects, ip)
	}
	sort.SliceStable(all, func(i, j int) bool { return all[i].MergedAt.Before(all[j].MergedAt) })

	per := 12000
	if limit/3 < per {
		per = limit / 3
	}
	// The index file is handed to the model too: its head and its closing account of what was left out are
	// set aside first, and each request is counted with its own line there.
	used := learnTokens(learnBundleHead) + learnIndexTail
	stopped := map[string]bool{}
	var listing []string
	for _, r := range all {
		name := r.Project.Name()
		if stopped[name] {
			ix.LeftOut["requests_over_limit"]++
			addLeft(&ix, name)
			continue
		}
		id := fmt.Sprintf("M%d", len(ix.Requests)+1)
		for _, n := range requestPeople(r) {
			people[n] = true
		}
		var repair *learnRepair
		if rep, notes := findRepair(*r, func(from, to string) ([]learnFile, error) {
			return hostFor(r.Project.Kind).changed(r.Project, from, to)
		}, checkPaths); rep != nil {
			rep.ID = fmt.Sprintf("R%d", len(ix.Repairs)+1)
			rep.Request, rep.URL = id, r.URL
			repair = rep
		} else {
			for _, n := range notes {
				ix.Notes = append(ix.Notes, id+": "+n)
			}
		}
		text, cut := renderRequest(id, *r, repair, per)
		line := fmt.Sprintf("- %s: %s (%s), %s changed%s\n", id, name, r.URL, countOf(len(r.Files), "file", "files"), repairWords(repair))
		if used+learnTokens(text)+learnTokens(line) > limit {
			// Oldest first: this one and every newer one of its project wait for the next run, whose mark stops here.
			stopped[name] = true
			ix.LeftOut["requests_over_limit"]++
			addLeft(&ix, name)
			continue
		}
		used += learnTokens(text) + learnTokens(line)
		for k, v := range cut {
			ix.LeftOut[k] += v
		}
		if err := os.WriteFile(filepath.Join(dir, "bundle", id+".md"), []byte(text), 0o600); err != nil {
			return err
		}
		ir := learnIndexReq{ID: id, Project: name, Repo: r.Project.Repo(), Kind: r.Project.Kind, Target: r.Target, URL: r.URL}
		for _, f := range r.Files {
			ir.Files = append(ir.Files, learnFile{Path: f.Path, Status: f.Status})
		}
		if repair != nil {
			ir.Repair = repair.ID
			ix.Repairs = append(ix.Repairs, *repair)
		}
		ix.Requests = append(ix.Requests, ir)
		listing = append(listing, line)
		for _, u := range r.Unread {
			ix.Unread = append(ix.Unread, id+": "+u)
		}
		m := ix.Marks[name]
		if r.MergedAt.After(m.Through) {
			m = learnMark{Kind: m.Kind, Through: r.MergedAt}
		}
		m.At = append(m.At, r.Number)
		ix.Marks[name] = m
		for i := range ix.Projects {
			if ix.Projects[i].Name() == name {
				ix.Projects[i].Read++
			}
		}
	}
	left := leftOutWords(ix)
	head := learnBundleHead + strings.Join(listing, "")
	tail := ""
	if len(left) > 0 {
		tail = "\nLeft out by the collecting script:\n- " + strings.Join(left, "\n- ") + "\n"
	}
	head += tail
	used += learnTokens(tail) - learnIndexTail
	ix.Tokens = used
	if err := os.WriteFile(filepath.Join(dir, "bundle", "INDEX.md"), []byte(head), 0o600); err != nil {
		return err
	}
	names2 := make([]string, 0, len(people))
	for n := range people {
		names2 = append(names2, n)
	}
	sort.Strings(names2)
	b, _ := json.MarshalIndent(names2, "", " ")
	if err := os.WriteFile(filepath.Join(dir, "private", "names.json"), b, 0o600); err != nil {
		return err
	}
	b, _ = json.MarshalIndent(ix, "", " ")
	if err := os.WriteFile(filepath.Join(dir, "index.json"), append(b, '\n'), 0o600); err != nil {
		return err
	}

	fmt.Fprintf(learnOut, "read %s from %s\n", countOf(len(ix.Requests), "merged request", "merged requests"), countOf(len(ix.Projects), "project", "projects"))
	for _, p := range ix.Projects {
		line := fmt.Sprintf("  %s: %d read, merged since %s", p.Name(), p.Read, p.Since)
		if p.Left > 0 {
			line += fmt.Sprintf("; %d wait for the next run", p.Left)
		}
		fmt.Fprintln(learnOut, line)
	}
	fmt.Fprintf(learnOut, "kept %d comments; dropped %d from bots, %d the host wrote, %d small talk\n",
		ix.LeftOut["comments_kept"], ix.LeftOut["bot_comments"], ix.LeftOut["system_notes"], ix.LeftOut["small_talk"])
	var reps []string
	for _, r := range ix.Repairs {
		reps = append(reps, r.ID+" in "+r.Request)
	}
	if len(reps) == 0 {
		fmt.Fprintln(learnOut, "repairs found by script: none")
	} else {
		fmt.Fprintf(learnOut, "repairs found by script: %d (%s)\n", len(reps), strings.Join(reps, ", "))
	}
	if len(left) > 0 {
		fmt.Fprintln(learnOut, "left out: "+strings.Join(left, "; "))
	}
	for _, u := range ix.Unread {
		fmt.Fprintln(learnOut, "not read: "+u)
	}
	for _, n := range ix.Notes {
		fmt.Fprintln(learnOut, "note: "+n)
	}
	fmt.Fprintf(learnOut, "bundle: %s (about %d of %d tokens)\n", filepath.Join(dir, "bundle"), used, limit)
	if len(ix.Requests) == 0 {
		fmt.Fprintln(learnOut, "nothing merged since the last run: there is nothing to learn from")
	}
	return nil
}

func addLeft(ix *learnIndex, project string) {
	for i := range ix.Projects {
		if ix.Projects[i].Name() == project {
			ix.Projects[i].Left++
		}
	}
}

func containsInt(list []int, n int) bool {
	for _, v := range list {
		if v == n {
			return true
		}
	}
	return false
}

func repairWords(r *learnRepair) string {
	if r == nil {
		return ""
	}
	return ", repair " + r.ID + " found by script"
}

// leftOutWords says in plain words what the script kept from the model, largest matters first.
func leftOutWords(ix learnIndex) []string {
	var out []string
	add := func(key, one, many string) {
		if n := ix.LeftOut[key]; n == 1 {
			out = append(out, "1 "+one)
		} else if n > 1 {
			out = append(out, fmt.Sprintf("%d %s", n, many))
		}
	}
	add("requests_over_limit", "merged request over the token limit, read next run", "merged requests over the token limit, read next run")
	add("requests_over_count", "merged request over the count for one run, read next run", "merged requests over the count for one run, read next run")
	add("diffs_cut", "file's changes cut short", "files' changes cut short")
	add("diffs_dropped", "file's changes left out for size", "files' changes left out for size")
	add("comments_cut", "comment cut short", "comments cut short")
	add("comments_dropped", "comment left out for size", "comments left out for size")
	add("descriptions_cut", "description cut short", "descriptions cut short")
	return out
}

// learnDone records how far each project was read and removes the collected text. It runs only once a run has
// reached its end, so a run a person abandons reads the same requests again.
func learnDone() error {
	ix, dir, err := loadLearnIndex()
	if err != nil {
		return err
	}
	state := loadLearnState()
	for name, m := range ix.Marks {
		if m.Through.IsZero() {
			continue
		}
		state.Projects[name] = m
		fmt.Fprintf(learnOut, "%s: read through %s\n", name, m.Through.Format("2006-01-02 15:04 MST"))
	}
	if err := saveLearnState(state); err != nil {
		return err
	}
	return os.RemoveAll(dir)
}

// learnProjects prints the projects earlier runs read, each in the form collect takes, so a person can ask for
// the same ones again.
func learnProjects() error {
	state := loadLearnState()
	names := make([]string, 0, len(state.Projects))
	for n := range state.Projects {
		names = append(names, n)
	}
	sort.Strings(names)
	if len(names) == 0 {
		fmt.Fprintln(learnOut, "no project has been read yet")
	}
	for _, n := range names {
		m := state.Projects[n]
		fmt.Fprintf(learnOut, "%s:%s  read through %s\n", m.Kind, n, m.Through.Format("2006-01-02"))
	}
	return nil
}

const learnHubNotesHead = `# Hub notes about files these requests changed

These are notes your team already holds. When a lesson belongs in one of them, propose an update with its key as
the target. When a merged request shows that one is wrong, propose a dispute or a supersede with its key as the
target.
`

// learnNotes finds the team hubs' notes about the files the collected requests changed. It prints one line for
// each and writes their text beside the requests, inside the same token limit, so the reading agent can hold
// them against what merged: a note is changed before one is added, and one the code contradicts is disputed.
// A private note is never read: what the reading agent is handed can come back in a note the team sees.
func learnNotes(indexFlag string) error {
	ix, dir, err := loadLearnIndex()
	if err != nil {
		return err
	}
	h, _, err := openFromFlag(indexFlag)
	if err != nil {
		return err
	}
	defer h.Close()
	flags, err := teamHubFlags(h.DB)
	if err != nil {
		return err
	}
	fmt.Fprintln(learnOut, "search team hubs only:"+flags)
	rows, err := h.DB.Query(`SELECT key, title, COALESCE(applies_to,'[]'), COALESCE(body,'') FROM entries WHERE status='active' AND hidden='' AND visibility='team' ORDER BY title`)
	if err != nil {
		return err
	}
	defer rows.Close()
	file := filepath.Join(dir, "bundle", "HUB-NOTES.md")
	os.Remove(file)
	text, n, more := learnHubNotesHead, 0, 0
	used := ix.Tokens + learnTokens(learnHubNotesHead)
	for rows.Next() {
		var key, title, at, body string
		if err := rows.Scan(&key, &title, &at, &body); err != nil {
			return err
		}
		var refs, in []string
		json.Unmarshal([]byte(at), &refs)
		for _, r := range ix.Requests {
			if noteAbout(refs, r) {
				in = append(in, r.ID)
			}
		}
		if len(in) == 0 {
			continue
		}
		body, _ = cutRunes(strings.TrimSpace(body), learnHubNoteRunes)
		part := fmt.Sprintf("\n## [%s] %s\n\napplies to: %s\nfiles changed in: %s\n\n%s\n", key, title, strings.Join(refs, ", "), strings.Join(in, ", "), body)
		if n >= 12 || used+learnTokens(part) > ix.Limit {
			more++
			continue
		}
		n++
		used += learnTokens(part)
		text += part
		fmt.Fprintf(learnOut, "[%s] %s  (files changed in %s)\n", key, title, strings.Join(in, ", "))
	}
	if more > 0 {
		fmt.Fprintf(learnOut, "left out: %s about these files, over the count or the token limit for one run\n", countOf(more, "more hub note", "more hub notes"))
	}
	if n == 0 {
		fmt.Fprintln(learnOut, "no hub note is about a file these requests changed")
		return nil
	}
	fmt.Fprintf(learnOut, "bundle with these notes: about %d of %d tokens\n", used, ix.Limit)
	return os.WriteFile(file, []byte(text), 0o600)
}

// teamHubFlags is the --hub flag of each hub a team reads, for the session's own searches: it looks for a note
// that already holds a lesson, and a search without them would read private notes too.
func teamHubFlags(db *sql.DB) (string, error) {
	rows, err := db.Query(`SELECT name FROM hubs WHERE visibility='team' ORDER BY name`)
	if err != nil {
		return "", err
	}
	defer rows.Close()
	flags := ""
	for rows.Next() {
		var name string
		if err := rows.Scan(&name); err != nil {
			return "", err
		}
		flags += " --hub " + name
	}
	if flags == "" {
		flags = " none is set up"
	}
	return flags, rows.Err()
}

// noteAbout reports whether one of a note's path: refs names a file the request changed, in the request's repo.
func noteAbout(refs []string, r learnIndexReq) bool {
	for _, ref := range refs {
		m := appliesToRe.FindStringSubmatch(ref)
		if m == nil || m[1] != r.Repo {
			continue
		}
		for _, f := range r.Files {
			if ok, _ := doublestar.Match(m[2], f.Path); ok {
				return true
			}
		}
	}
	return false
}
