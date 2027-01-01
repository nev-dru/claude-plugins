package main

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
)

// Repo views are the files `ctx sync` writes into the repo it runs in: docs/ctx/INDEX.md (every active team
// entry for the repo, grouped by scope, within viewBudget bytes) and .claude/rules/ctx-<scope>.md (pointer
// rules that fire on the entries' path globs). Only team-visibility hubs contribute: these files are committed
// and shared, so a private note never reaches them. A note that held hidden characters
// stays out too: agents load these files unasked. A note past its age limit stays in and is marked with the
// date of its last change. These files wait, unchanged, for the next sync that writes them, and an age would
// be wrong the day after; the date stays true. A note that passes its limit in that time has no mark yet.
const viewBudget = 8000

// reposOf names the repos an entry applies to: repo:<r> and path:<r>//<glob>.
func reposOf(applies []string) []string {
	var out []string
	for _, r := range applies {
		switch {
		case strings.HasPrefix(r, "repo:"):
			out = append(out, strings.TrimPrefix(r, "repo:"))
		case strings.HasPrefix(r, "path:"):
			out = append(out, strings.SplitN(strings.TrimPrefix(r, "path:"), "//", 2)[0])
		}
	}
	return out
}

// pathGlobs are an entry's path: globs for one repo.
func pathGlobs(applies []string, repo string) []string {
	var out []string
	for _, r := range applies {
		if parts := strings.SplitN(strings.TrimPrefix(r, "path:"), "//", 2); strings.HasPrefix(r, "path:") && len(parts) == 2 && parts[0] == repo {
			out = append(out, parts[1])
		}
	}
	return out
}

type viewEntry struct {
	key, title, summary, scope string
	old                        string // "" while the note is within its age limit, else the mark its lines carry
	applies                    []string
}

var ruleSlugRe = regexp.MustCompile(`[^A-Za-z0-9_.-]+`)

func ruleSlug(s string) string {
	if s = strings.Trim(ruleSlugRe.ReplaceAllString(s, "-"), "-"); s == "" {
		return "other"
	}
	return s
}

// generateViews returns the repo's view files (path relative to the repo → content) from the index.
func generateViews(db *sql.DB, repo string) (map[string]string, error) {
	rows, err := db.Query(`SELECT key, title, summary, scope, applies_to, COALESCE(updated,''), COALESCE(date,''), COALESCE(stale_days,0)
		FROM entries WHERE status='active' AND visibility='team' AND hidden='' ORDER BY title`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	now := cardNow()
	groups := map[string][]viewEntry{}
	for rows.Next() {
		var e viewEntry
		var at, updated, date string
		var staleDays int
		if err := rows.Scan(&e.key, &e.title, &e.summary, &e.scope, &at, &updated, &date, &staleDays); err != nil {
			return nil, err
		}
		if since, _, old := noteAge(updated, date, staleDays, now); old {
			e.old = "  (⚠ old: last changed " + since + ")"
		}
		json.Unmarshal([]byte(at), &e.applies)
		for _, r := range reposOf(e.applies) {
			if r == repo {
				groups[e.scope] = append(groups[e.scope], e)
				break
			}
		}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	out := map[string]string{}
	if len(groups) == 0 {
		return out, nil
	}
	names := make([]string, 0, len(groups))
	for g := range groups {
		names = append(names, g)
	}
	sort.Strings(names)
	lines := []string{"# Team knowledge index (" + repo + ")", "", "Fetch an entry: `ctx get <ID>`. Search: `ctx search \"<question>\"`.", ""}
	for _, g := range names {
		lines = append(lines, "## "+g)
		for _, e := range groups[g] {
			lines = append(lines, fmt.Sprintf("- [%s] %s%s — %s", e.key, e.title, e.old, e.summary))
		}
		lines = append(lines, "")
	}
	text := strings.Join(lines, "\n")
	if len(text) > viewBudget {
		marker := "(index truncated to budget; use ctx search)"
		var keep []string
		for _, l := range lines {
			if len(strings.Join(append(append(append([]string{}, keep...), l), "", marker), "\n")) > viewBudget {
				break
			}
			keep = append(keep, l)
		}
		text = strings.Join(append(keep, "", marker), "\n")
	}
	out["docs/ctx/INDEX.md"] = text + "\n"
	for _, g := range names {
		globSet := map[string]bool{}
		var ptrs []string
		for _, e := range groups[g] {
			gl := pathGlobs(e.applies, repo)
			for _, x := range gl {
				globSet[x] = true
			}
			if len(gl) > 0 {
				ptrs = append(ptrs, fmt.Sprintf("- [%s] %s%s → ctx get %s", e.key, e.title, e.old, e.key))
			}
		}
		if len(globSet) == 0 {
			continue
		}
		globs := make([]string, 0, len(globSet))
		for x := range globSet {
			globs = append(globs, x)
		}
		sort.Strings(globs)
		var b strings.Builder
		b.WriteString("---\npaths:\n")
		for _, x := range globs {
			fmt.Fprintf(&b, "  - %q\n", x)
		}
		b.WriteString("---\n" + strings.Join(ptrs, "\n") + "\n")
		out[".claude/rules/ctx-"+ruleSlug(g)+".md"] = b.String()
	}
	return out, nil
}

var ruleName = regexp.MustCompile(`^\.claude/rules/ctx-[A-Za-z0-9_.-]+\.md$`)

// allowedView admits only the two generated shapes, relative and without traversal, so writeViews can
// never touch another file even if a view path were wrong.
func allowedView(rel string) bool {
	if strings.HasPrefix(rel, "/") || strings.Contains(rel, "..") || strings.Contains(rel, "\\") {
		return false
	}
	return rel == "docs/ctx/INDEX.md" || ruleName.MatchString(rel)
}

// writeViews writes the repo's views into cwd and prunes stale ctx-*.md rules. Files it did not generate are
// never touched.
func writeViews(db *sql.DB, repo, cwd string) ([]string, error) {
	views, err := generateViews(db, repo)
	if err != nil {
		return nil, err
	}
	rels := make([]string, 0, len(views))
	for rel := range views {
		rels = append(rels, rel)
	}
	sort.Strings(rels)
	wanted := map[string]bool{}
	var written []string
	for _, rel := range rels {
		if !allowedView(rel) {
			return nil, fmt.Errorf("refusing to write view %q: not a generated path under docs/ctx or .claude/rules", rel)
		}
		full := filepath.Join(cwd, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(full), 0o755); err != nil {
			return nil, err
		}
		if err := os.WriteFile(full, []byte(views[rel]), 0o644); err != nil {
			return nil, err
		}
		wanted[rel] = true
		written = append(written, rel)
	}
	rulesDir := filepath.Join(cwd, ".claude", "rules")
	if ents, err := os.ReadDir(rulesDir); err == nil {
		for _, e := range ents {
			n := e.Name()
			if strings.HasPrefix(n, "ctx-") && strings.HasSuffix(n, ".md") && !wanted[".claude/rules/"+n] {
				os.Remove(filepath.Join(rulesDir, n))
			}
		}
	}
	return written, nil
}
