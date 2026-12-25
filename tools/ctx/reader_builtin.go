// ctx/reader_builtin.go
package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
)

// readHub reads one hub with the reader its (resolved) format names. A HUB.md that is missing or cannot be
// parsed falls back to the plain reader with a warning, so the hub stays searchable.
func readHub(h Hub) readResult {
	switch h.Format {
	case "builtin:ctx-agent":
		return readAgentHub(h)
	case "builtin:ctx-personal":
		return readPersonalHub(h)
	case "builtin:claude-memory":
		return readMemoryHub(h)
	case "builtin:repo-docs":
		return readRepoDocsHub(h)
	case "hub", "local":
		b, err := os.ReadFile(hubSpecPath(h))
		if err != nil {
			r := readMarkdownHub(h, nil)
			r.Warning = "HUB.md not found: read as plain markdown"
			return r
		}
		spec, err := parseHubSpec(string(b))
		if err != nil {
			r := readMarkdownHub(h, nil)
			r.Warning = err.Error() + " (read as plain markdown)"
			return r
		}
		return readMarkdownHub(h, spec)
	}
	return readMarkdownHub(h, nil) // plain, and draft until its HUB.md is accepted
}

// scanReposFn finds the repos under the code roots; tests count its calls.
var scanReposFn = scanRepos

var repoDocDirs = []string{"docs/research", "docs/specs", "docs/plans", "docs/superpowers/specs", "docs/superpowers/plans"}

// readRoots are the folders a hub's reader reads: for fingerprints, vector indexing and nesting checks.
func readRoots(h Hub) []string {
	var out []string
	switch h.Format {
	case "query":
		return nil
	case "builtin:repo-docs":
		for _, r := range scanReposFn(loadConfig().CodeRoots) {
			for _, sub := range repoDocDirs {
				if d := filepath.Join(r.Path, sub); dirExists(d) {
					out = append(out, d)
				}
			}
		}
		return out
	case "builtin:ctx-personal":
		for _, sub := range []string{"entries", "projects"} {
			if d := filepath.Join(h.Root(), sub); dirExists(d) {
				out = append(out, d)
			}
		}
		return out
	}
	return h.Roots()
}

type fileDates struct{ created, updated string }

// gitFileDates maps each file name under dir to its first and last commit dates, from one git log.
func gitFileDates(repo, dir string) map[string]fileDates {
	out := map[string]fileDates{}
	b, err := exec.Command("git", "-C", repo, "log", "--format=%x00%cs", "--name-only", "--", dir).Output()
	if err != nil {
		return out
	}
	date := ""
	for _, line := range strings.Split(string(b), "\n") {
		if strings.HasPrefix(line, "\x00") {
			date = line[1:]
			continue
		}
		if line = strings.TrimSpace(line); line == "" || date == "" {
			continue
		}
		name := filepath.Base(line)
		d := out[name]
		if d.updated == "" {
			d.updated = date // the log is newest first
		}
		d.created = date
		out[name] = d
	}
	return out
}

// agentScope groups a team entry: its component, else its first domain label, else its repo, else "hub".
func agentScope(fm map[string]any) string {
	refs := stringList(fm["applies_to"])
	for _, r := range refs {
		if strings.HasPrefix(r, "component:") {
			return strings.TrimPrefix(r, "component:")
		}
	}
	if dom := labelsOf(fm["labels"])["domain"]; len(dom) > 0 {
		return dom[0]
	}
	for _, r := range refs {
		if strings.HasPrefix(r, "repo:") {
			return strings.TrimPrefix(r, "repo:")
		}
	}
	return "hub"
}

// readAgentHub reads a ctx-agent hub (today's team hub): entries/*.md in the kb/v1 schema, dated from git
// history, review dates from kinds.yaml, supersession links, and the hub's sources.yaml and howto/ files.
func readAgentHub(h Hub) readResult {
	var res readResult
	root := h.Root()
	kinds := map[string]struct {
		ReviewDays int `yaml:"review_days"`
	}{}
	if b, err := os.ReadFile(filepath.Join(root, "kinds.yaml")); err == nil {
		yaml.Unmarshal(b, &kinds)
	}
	dates := gitFileDates(root, "entries")
	today := time.Now().Format("2006-01-02")
	files, _ := filepath.Glob(filepath.Join(root, "entries", "*.md"))
	sort.Strings(files)
	byID := map[string]int{}
	for _, p := range files {
		b, err := os.ReadFile(p)
		if err != nil {
			res.Skipped = append(res.Skipped, p)
			continue
		}
		fm, body, ok := parseFrontmatter(string(b))
		id := ""
		if ok {
			id = str(fm["id"])
		}
		if id == "" {
			res.Skipped = append(res.Skipped, p)
			continue
		}
		if _, dup := byID[id]; dup {
			res.Skipped = append(res.Skipped, p+" (duplicate id "+id+")")
			continue
		}
		d, ok := dates[filepath.Base(p)]
		if !ok {
			d = fileDates{today, today}
		}
		n := Note{Hub: h.Name, ID: id, Path: p, Body: body, Kind: str(fm["kind"]), Title: str(fm["title"]),
			Summary: str(fm["summary"]), Status: statusOf(fm), Scope: agentScope(fm), Date: dateOf(fm["date"]),
			Updated: d.updated, AppliesTo: stringList(fm["applies_to"]), Labels: labelsOf(fm["labels"]),
			Sources: stringList(fm["sources"]), ContentHash: hashBody(body), Copy: str(fm["copy"]), StaleDays: 365}
		if n.Date == "" {
			n.Date = d.updated // the card falls back to the last git update
		}
		days := kinds[n.Kind].ReviewDays
		if days == 0 {
			days = 180
		}
		if t, err := time.Parse("2006-01-02", d.updated); err == nil {
			n.ReviewBy = t.AddDate(0, 0, days).Format("2006-01-02")
		}
		key := n.Key()
		for _, t := range stringList(fm["supersedes"]) {
			n.Links = append(n.Links, Link{Src: key, Dst: noteKey(h.Name, t, false), Type: "supersedes"})
		}
		for _, t := range stringList(fm["related"]) {
			n.Links = append(n.Links, Link{Src: key, Dst: noteKey(h.Name, t, false), Type: "related"})
		}
		for _, ref := range n.AppliesTo {
			n.Links = append(n.Links, Link{Src: key, Dst: ref, Type: "applies_to"})
		}
		byID[id] = len(res.Notes)
		res.Notes = append(res.Notes, n)
	}
	for _, n := range res.Notes {
		for _, l := range n.Links {
			if l.Type != "supersedes" {
				continue
			}
			if i, ok := byID[strings.TrimPrefix(l.Dst, h.Name+"/")]; ok {
				res.Notes[i].SupersededBy = n.Key()
			}
		}
	}
	if b, err := os.ReadFile(filepath.Join(root, "sources.yaml")); err == nil {
		res.Extras.SourcesYAML = string(b)
	}
	howtos, _ := filepath.Glob(filepath.Join(root, "howto", "*.md"))
	for _, p := range howtos {
		if b, err := os.ReadFile(p); err == nil {
			if res.Extras.Howtos == nil {
				res.Extras.Howtos = map[string]string{}
			}
			res.Extras.Howtos[strings.TrimSuffix(filepath.Base(p), ".md")] = string(b)
		}
	}
	return res
}

// readPersonalHub reads the personal layer: entries/ (ctx new --local) and projects/ (the generated project map).
func readPersonalHub(h Hub) readResult {
	var res readResult
	seen := map[string]bool{}
	home, _ := os.UserHomeDir()
	for _, sub := range []string{"entries", "projects"} {
		files, _ := filepath.Glob(filepath.Join(h.Root(), sub, "*.md"))
		sort.Strings(files)
		for _, p := range files {
			b, err := os.ReadFile(p)
			if err != nil {
				res.Skipped = append(res.Skipped, p)
				continue
			}
			fm, body, ok := parseFrontmatter(string(b))
			if !ok || str(fm["id"]) == "" {
				res.Skipped = append(res.Skipped, p)
				continue
			}
			if seen[str(fm["id"])] {
				res.Skipped = append(res.Skipped, p+" (duplicate id "+str(fm["id"])+")")
				continue
			}
			seen[str(fm["id"])] = true
			n := Note{Hub: h.Name, ID: str(fm["id"]), Path: p, Body: body, Kind: str(fm["kind"]), Title: titleOf(fm, body, p),
				Summary: summaryOf(fm, body), Status: "active", Scope: "personal", Date: dateOf(fm["date"]),
				Updated: mtimeDate(p), ContentHash: hashBody(body), Copy: str(fm["copy"]), StaleDays: 365}
			if n.Kind == "" {
				n.Kind = "note"
			}
			if pp := str(fm["path"]); pp != "" {
				n.Scope = "~" + strings.TrimPrefix(pp, home)
			}
			if n.Kind == "project" {
				n.StaleDays = 0 // regenerated by every sync
			}
			res.Notes = append(res.Notes, n)
		}
	}
	return res
}

// memoryProject names the project a memory folder belongs to: the last dash-separated part of its slug.
func memoryProject(rel string) string {
	slug := strings.SplitN(filepath.ToSlash(rel), "/", 2)[0]
	parts := strings.Split(strings.Trim(slug, "-"), "-")
	return parts[len(parts)-1]
}

// readMemoryHub reads Claude Code's memory folders (ctx never writes them): type → kind,
// description → summary, modified → age. MEMORY.md is the index, not a memory.
func readMemoryHub(h Hub) readResult {
	var res readResult
	base := h.Root()
	for _, root := range h.Roots() {
		for _, p := range markdownFiles(root, h.Exclude) {
			if filepath.Base(p) == "MEMORY.md" {
				continue
			}
			b, err := os.ReadFile(p)
			if err != nil {
				res.Skipped = append(res.Skipped, p)
				continue
			}
			fm, body, ok := parseFrontmatter(string(b))
			if !ok {
				res.Skipped = append(res.Skipped, p)
				continue
			}
			meta, _ := fm["metadata"].(map[string]any)
			pick := func(k string) any {
				if v, ok := fm[k]; ok && v != nil {
					return v
				}
				if meta != nil {
					return meta[k]
				}
				return nil
			}
			rel, _ := filepath.Rel(base, p)
			n := Note{Hub: h.Name, ID: filepath.ToSlash(rel), Adopted: true, Path: p, Body: body, Status: "active",
				ContentHash: hashBody(body), StaleDays: 365, Kind: str(pick("type"))}
			if n.Kind == "" {
				n.Kind = "memory"
			}
			n.Title = strings.ReplaceAll(str(fm["name"]), "-", " ")
			if n.Title == "" {
				n.Title = strings.TrimSuffix(filepath.Base(p), ".md")
			}
			if n.Summary = str(fm["description"]); n.Summary == "" {
				n.Summary = firstLine(body)
			}
			if n.Updated = dateOf(pick("modified")); n.Updated == "" {
				n.Updated = mtimeDate(p)
			}
			n.Date = n.Updated
			n.Scope = memoryProject(rel)
			n.Display = n.Scope + " memory"
			res.Notes = append(res.Notes, n)
		}
	}
	return res
}

// readRepoDocsHub reads each mapped repo's dated research, specs and plans (repos found under code_roots).
func readRepoDocsHub(h Hub) readResult { return readRepoDocsAt(h, readRoots(h)) }

// repoOfDocsDir splits <repo>/<one of repoDocDirs> into the repo path; "" when dir is not such a folder.
func repoOfDocsDir(dir string) string {
	for _, sub := range repoDocDirs {
		if suffix := string(filepath.Separator) + filepath.FromSlash(sub); strings.HasSuffix(dir, suffix) {
			return strings.TrimSuffix(dir, suffix)
		}
	}
	return ""
}

// readRepoDocsAt reads the repo docs folders it is given (readRoots, or the folders the last full sync found).
func readRepoDocsAt(h Hub, dirs []string) readResult {
	var res readResult
	seen := map[string]bool{}
	for _, dir := range dirs {
		repoPath := repoOfDocsDir(dir)
		if repoPath == "" || !dirExists(dir) {
			continue
		}
		repo := filepath.Base(repoPath)
		for _, p := range markdownFiles(dir, h.Exclude) {
			b, err := os.ReadFile(p)
			if err != nil {
				res.Skipped = append(res.Skipped, p)
				continue
			}
			fm, body, ok := parseFrontmatter(string(b))
			if !ok {
				res.Skipped = append(res.Skipped, p)
				continue
			}
			rel, _ := filepath.Rel(repoPath, p)
			n := Note{Hub: h.Name, ID: repo + "/" + filepath.ToSlash(rel), Adopted: true, Path: p, Body: body,
				Scope: repo, Status: "active", Kind: docsKind(p), ContentHash: hashBody(body)}
			if n.Kind == "" {
				n.Kind = "doc"
			}
			n.Title = titleOf(fm, body, p)
			if n.Date = dateOf(fm["date"]); n.Date == "" {
				n.Date = datePrefixRe.FindString(filepath.Base(p))
			}
			if n.Summary = str(fm["question"]); n.Summary == "" {
				n.Summary = summaryOf(fm, body)
			}
			if str(fm["status"]) == "superseded" {
				n.Status = "superseded"
				n.Summary += " · superseded: read the newer research it names"
			}
			n.Updated = n.Date
			if n.Date == "" {
				n.Summary += " · undated: check before relying on it"
			}
			n.StaleDays = defaultStaleDays(n.Kind)
			if seen[n.Key()] {
				res.Skipped = append(res.Skipped, p+" (duplicate id "+n.ID+")")
				continue
			}
			seen[n.Key()] = true
			res.Notes = append(res.Notes, n)
		}
	}
	return res
}
