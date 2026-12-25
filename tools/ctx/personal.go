package main

import (
	"bufio"
	"crypto/sha1"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"syscall"
	"time"

	"github.com/oklog/ulid/v2"
)

// The personal layer lives only on this machine, under ~/.config/ctx/local/:
//   entries/   personal knowledge in the hub's entry format (any topic), written by `ctx new --local`
//   projects/  one generated file per git repo found under the configured code roots, with this
//              machine's path and pointers to that project's Claude memory files
// Nothing here is ever written into the hub or a release. A hub with vectors on also gets a vex index
// (keyword + embeddings) over the folders it reads, kept outside local/ at ~/.config/ctx/hubs/<hub>.vex.db.

const personalModel = "embeddinggemma:300m"

// Bounds on vex calls: a hung Ollama must never hang ctx search or pile up refreshes.
var (
	vexSearchTimeout = 4 * time.Second
	vexIndexTimeout  = 5 * time.Minute
)

func localDir() string { return filepath.Join(localCtxDir(), "local") }

func vexBin() string {
	if b := os.Getenv("CTX_VEX_BIN"); b != "" {
		return b
	}
	if p, err := exec.LookPath("vex"); err == nil {
		return p
	}
	return ""
}

func vexAvailable() bool {
	b := vexBin()
	if b == "" {
		return false
	}
	_, err := os.Stat(b)
	if err != nil {
		_, err = exec.LookPath(b)
	}
	return err == nil
}

type repoInfo struct {
	Path, Remote, LastCommit, Summary string
}

var skipDirs = map[string]bool{"node_modules": true, "vendor": true, ".venv": true, "venv": true, "dist": true,
	"build": true, "target": true, ".git": true, "__pycache__": true, "Library": true}

// scanRepos finds git repositories up to three levels below each root and stops at each repository.
func scanRepos(roots []string) []repoInfo {
	seen := map[string]bool{}
	var out []repoInfo
	var walk func(dir string, depth int)
	walk = func(dir string, depth int) {
		if _, err := os.Stat(filepath.Join(dir, ".git")); err == nil {
			if !seen[dir] {
				seen[dir] = true
				out = append(out, describeRepo(dir))
			}
			return
		}
		if depth >= 3 {
			return
		}
		ents, err := os.ReadDir(dir)
		if err != nil {
			return
		}
		for _, e := range ents {
			if e.IsDir() && !skipDirs[e.Name()] && !strings.HasPrefix(e.Name(), ".") {
				walk(filepath.Join(dir, e.Name()), depth+1)
			}
		}
	}
	for _, r := range roots {
		walk(r, 0)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Path < out[j].Path })
	return out
}

func git(dir string, args ...string) string {
	out, err := exec.Command("git", append([]string{"-C", dir}, args...)...).Output()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(out))
}

func describeRepo(dir string) repoInfo {
	return repoInfo{Path: dir, Remote: git(dir, "remote", "get-url", "origin"),
		LastCommit: git(dir, "log", "-1", "--format=%cs"), Summary: readmeSummary(dir)}
}

var sentenceEnd = regexp.MustCompile(`[.!?](\s|$)`)

// readmeSummary is the first sentence of the README's first prose paragraph (no headings, badges or code).
func readmeSummary(dir string) string {
	for _, name := range []string{"README.md", "README", "readme.md", "README.txt"} {
		f, err := os.Open(filepath.Join(dir, name))
		if err != nil {
			continue
		}
		defer f.Close()
		sc := bufio.NewScanner(f)
		var para []string
		inCode := false
		for sc.Scan() {
			line := strings.TrimSpace(sc.Text())
			if strings.HasPrefix(line, "```") {
				inCode = !inCode
				continue
			}
			if inCode || strings.HasPrefix(line, "#") || strings.HasPrefix(line, "[![") || strings.HasPrefix(line, "!") || strings.HasPrefix(line, "<") {
				if len(para) > 0 {
					break
				}
				continue
			}
			if line == "" {
				if len(para) > 0 {
					break
				}
				continue
			}
			para = append(para, line)
		}
		text := strings.Join(para, " ")
		if loc := sentenceEnd.FindStringIndex(text); loc != nil {
			text = text[:loc[0]+1]
		}
		if len(text) > 200 {
			text = strings.TrimSpace(text[:197]) + "…"
		}
		return text
	}
	return ""
}

var remoteRe = regexp.MustCompile(`^(?:[a-z+]+://)?(?:[^@/]+@)?([^:/]+)[:/](.+?)(?:\.git)?/?$`)

// normalizeRemote turns ssh and https forms of a git URL into host/owner/repo for matching.
func normalizeRemote(u string) string {
	m := remoteRe.FindStringSubmatch(strings.TrimSpace(u))
	if m == nil {
		return strings.TrimSpace(u)
	}
	return strings.ToLower(m[1]) + "/" + m[2]
}

// projectID is readable and unique: the path slug plus a short hash of the exact path, so foo/bar and
// foo-bar never collide.
func projectID(path string) string {
	home, _ := os.UserHomeDir()
	rel := strings.TrimPrefix(path, home)
	sum := sha1.Sum([]byte(path))
	return "P" + slugRe.ReplaceAllString(rel, "-") + "-" + hex.EncodeToString(sum[:])[:6]
}

func claudeMemoryDir(path string) string {
	home, _ := os.UserHomeDir()
	return filepath.Join(home, ".claude", "projects", slugRe.ReplaceAllString(path, "-"), "memory")
}

// claudeMemoryDirs lists the Claude memory directories that belong to a repo: its own, any subfolder's
// (sessions started inside the repo), and its immediate parent's when that parent is not a code root
// (a folder that groups this one project). Only directories that exist are returned.
func claudeMemoryDirs(repo string, roots []string) []string {
	home, _ := os.UserHomeDir()
	base := filepath.Join(home, ".claude", "projects")
	own := slugRe.ReplaceAllString(repo, "-")
	var out []string
	add := func(d string) {
		if st, err := os.Stat(filepath.Join(d, "MEMORY.md")); err == nil && !st.IsDir() {
			out = append(out, d)
		}
	}
	add(filepath.Join(base, own, "memory"))
	// Subfolders: only real directories inside the repo (two levels), so a sibling such as
	// app-web never lends its memory to app.
	var walk func(dir string, depth int)
	walk = func(dir string, depth int) {
		if depth > 2 {
			return
		}
		ents, err := os.ReadDir(dir)
		if err != nil {
			return
		}
		for _, e := range ents {
			if !e.IsDir() || skipDirs[e.Name()] || strings.HasPrefix(e.Name(), ".") {
				continue
			}
			sub := filepath.Join(dir, e.Name())
			add(filepath.Join(base, slugRe.ReplaceAllString(sub, "-"), "memory"))
			walk(sub, depth+1)
		}
	}
	walk(repo, 1)
	parent := filepath.Dir(repo)
	isRoot := false
	for _, r := range roots {
		if filepath.Clean(r) == parent {
			isRoot = true
		}
	}
	if !isRoot && parent != home {
		add(filepath.Join(base, slugRe.ReplaceAllString(parent, "-"), "memory"))
	}
	return out
}

var mdLink = regexp.MustCompile(`\[([^\]]+)\]\(([^)]+)\)`)

func yamlQuote(s string) string { return "'" + strings.ReplaceAll(s, "'", "''") + "'" }

// projectFile renders the generated personal entry for one repo. hubByRemote maps a normalized remote
// to the id of the hub catalog entry for that project.
func projectFile(r repoInfo, hubByRemote map[string]string) string {
	summary := r.Summary
	if summary == "" {
		summary = "Local git repository " + filepath.Base(r.Path) + " (no README summary)."
	}
	var b strings.Builder
	fmt.Fprintf(&b, "---\nschema: kb/v1\nid: %s\nkind: project\ntier: personal\ntitle: %s\nsummary: %s\npath: %s\n",
		projectID(r.Path), yamlQuote(filepath.Base(r.Path)), yamlQuote(summary), yamlQuote(r.Path))
	if r.Remote != "" {
		fmt.Fprintf(&b, "remote: %s\n", yamlQuote(r.Remote))
		if id := hubByRemote[normalizeRemote(r.Remote)]; id != "" {
			fmt.Fprintf(&b, "hub_id: %s\n", id)
		}
	}
	if r.LastCommit != "" {
		fmt.Fprintf(&b, "last_commit: %s\n", r.LastCommit)
	}
	mems := claudeMemoryDirs(r.Path, loadConfig().CodeRoots)
	for i, m := range mems {
		if i == 0 {
			fmt.Fprintf(&b, "memory_dir: %s\n", yamlQuote(m))
		} else {
			fmt.Fprintf(&b, "memory_dir_%d: %s\n", i+1, yamlQuote(m))
		}
	}
	fmt.Fprintf(&b, "---\n## Where\n%s", r.Path)
	if r.Remote != "" {
		fmt.Fprintf(&b, " (origin %s)", r.Remote)
	} else {
		b.WriteString(" (no remote: local only)")
	}
	b.WriteString("\n")
	for _, mem := range mems {
		idx, err := os.ReadFile(filepath.Join(mem, "MEMORY.md"))
		if err != nil {
			continue
		}
		fmt.Fprintf(&b, "\n## Claude memory (%s)\n", mem)
		for _, line := range strings.Split(string(idx), "\n") {
			line = strings.TrimSpace(line)
			if line == "" || strings.HasPrefix(line, "#") {
				continue
			}
			line = mdLink.ReplaceAllStringFunc(line, func(m string) string {
				p := mdLink.FindStringSubmatch(m)
				target := p[2]
				if !filepath.IsAbs(target) {
					target = filepath.Join(mem, target)
				}
				return p[1] + " → " + target
			})
			b.WriteString(line + "\n")
		}
	}
	return b.String()
}

// hubProjects maps normalized git remotes to hub `project` entry ids, from the installed hub index.
func hubProjects() map[string]string {
	out := map[string]string{}
	idx, _, err := locateIndex("")
	if err != nil {
		return out
	}
	db, err := OpenIndex(idx)
	if err != nil {
		return out
	}
	defer db.Close()
	rows, err := db.Query(`SELECT key, COALESCE(sources,'[]') FROM entries WHERE kind='project' AND status='active' AND visibility='team'`)
	if err != nil {
		return out
	}
	defer rows.Close()
	for rows.Next() {
		var id, src string
		rows.Scan(&id, &src)
		var list []string
		json.Unmarshal([]byte(src), &list)
		for _, s := range list {
			if strings.Contains(s, "github.com") || strings.Contains(s, "gitlab") {
				out[normalizeRemote(s)] = id
			}
		}
	}
	return out
}

func withoutFlag(args []string, flag string) []string {
	var out []string
	for _, a := range args {
		if a != flag {
			out = append(out, a)
		}
	}
	return out
}

// runDetached starts `ctx <args>` in its own process group, logging to local/<log>, and returns at once.
func runDetached(log string, args ...string) error {
	self, err := os.Executable()
	if err != nil {
		return err
	}
	os.MkdirAll(localDir(), 0o755)
	logf, err := os.OpenFile(filepath.Join(localDir(), log), os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
	if err != nil {
		return err
	}
	cmd := exec.Command(self, args...)
	cmd.Stdout, cmd.Stderr = logf, logf
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	if err := cmd.Start(); err != nil {
		return err
	}
	return cmd.Process.Release()
}

// newLocalEntry writes a personal entry (any topic) under local/entries and returns its path.
func newLocalEntry(kind, title string) (string, error) {
	if kind == "" || title == "" {
		return "", fmt.Errorf("usage: ctx new --local <kind> \"<title>\" (kinds: preference, fact, note, or any hub kind)")
	}
	dir := filepath.Join(localDir(), "entries")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return "", err
	}
	id := ulid.Make().String()
	body := fmt.Sprintf("---\nschema: kb/v1\nid: %s\nkind: %s\ntier: personal\ntitle: %s\nsummary: 'CONFIRM: one or two sentences someone could act on'\ndate: %s\n---\n",
		id, kind, yamlQuote(title), time.Now().Format("2006-01-02"))
	p := filepath.Join(dir, id+".md")
	return p, os.WriteFile(p, []byte(body), 0o644)
}

var _ = sql.ErrNoRows

// lockFile takes a lock file holding its owner's pid. It is stale only when that process is gone, and unlock
// removes it only while it is still ours.
func lockFile(p string) (func(), bool) {
	os.MkdirAll(filepath.Dir(p), 0o755)
	me := fmt.Sprintf("%d", os.Getpid())
	for i := 0; i < 2; i++ {
		f, err := os.OpenFile(p, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o644)
		if err == nil {
			fmt.Fprintln(f, me)
			f.Close()
			return func() {
				if b, err := os.ReadFile(p); err == nil && strings.TrimSpace(string(b)) == me {
					os.Remove(p)
				}
			}, true
		}
		b, _ := os.ReadFile(p)
		var pid int
		fmt.Sscanf(strings.TrimSpace(string(b)), "%d", &pid)
		if pid > 0 && syscall.Kill(pid, 0) == nil {
			return func() {}, false // the owner is alive
		}
		os.Remove(p) // owner gone: take over
	}
	return func() {}, false
}

// writeProjectFiles regenerates the project map under <local>/projects: one file per git repo under the code
// roots, removing files for repos that are gone. It returns how many files it wrote.
func writeProjectFiles(local string) (int, error) {
	projDir := filepath.Join(local, "projects")
	if err := os.MkdirAll(projDir, 0o755); err != nil {
		return 0, err
	}
	os.MkdirAll(filepath.Join(local, "entries"), 0o755)
	hub := hubProjects()
	keep := map[string]bool{}
	written := 0
	for _, r := range scanRepos(loadConfig().CodeRoots) {
		name := projectID(r.Path) + ".md"
		keep[name] = true
		text := projectFile(r, hub)
		p := filepath.Join(projDir, name)
		if old, err := os.ReadFile(p); err == nil && string(old) == text {
			continue
		}
		if err := os.WriteFile(p, []byte(text), 0o644); err != nil {
			return written, err
		}
		written++
	}
	if ents, err := os.ReadDir(projDir); err == nil {
		for _, e := range ents {
			if !keep[e.Name()] {
				os.Remove(filepath.Join(projDir, e.Name()))
			}
		}
	}
	return written, nil
}
