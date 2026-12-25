package main

import (
	"database/sql"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"

	"gopkg.in/yaml.v3"
)

// sourceSpec is one sources.yaml entry. Team sources ship inside the index (the hub's sources.yaml);
// personal sources live in ~/.config/ctx/sources.yaml on one machine and are never published.
// A source whose `requires` binary is not on PATH is unavailable on this machine.
type sourceSpec struct {
	Description string `yaml:"description" json:"description"`
	Kind        string `yaml:"kind" json:"kind"`
	Query       string `yaml:"query" json:"query,omitempty"`
	Default     bool   `yaml:"default" json:"-"`
	Howto       string `yaml:"howto" json:"-"`
	Requires    string `yaml:"requires" json:"-"`
	Match       string `yaml:"match" json:"-"` // text that identifies this source in a command when several share a binary
	Tier        string `yaml:"-" json:"tier"`
	Available   bool   `yaml:"-" json:"-"`
}

func localCtxDir() string {
	home, _ := os.UserHomeDir()
	return filepath.Join(home, ".config", "ctx")
}

func available(s sourceSpec) bool {
	if s.Requires == "" {
		return true
	}
	_, err := exec.LookPath(s.Requires)
	return err == nil
}

func sortedNames(m map[string]sourceSpec) []string {
	names := make([]string, 0, len(m))
	for n := range m {
		names = append(names, n)
	}
	sort.Strings(names)
	return names
}

func sources(db *sql.DB) ([]string, error) {
	m, err := loadAllSources(db)
	if err != nil {
		return nil, err
	}
	var out []string
	for _, n := range sortedNames(m) {
		s := m[n]
		q := s.Query
		if q == "" {
			q = "natural"
		}
		line := fmt.Sprintf("%s · %s · %s · query:%s · %s", n, s.Tier, s.Kind, q, s.Description)
		if !s.Available {
			line = fmt.Sprintf("%s · %s · %s · not installed (needs %s) · %s", n, s.Tier, s.Kind, s.Requires, s.Description)
		}
		out = append(out, line)
	}
	return out, nil
}

// howto returns a source's usage notes: team howtos ship in the index, personal ones are files
// under ~/.config/ctx (the entry's `howto:` path, default howto/<name>.md).
func howto(db *sql.DB, source string) (string, error) {
	var content string
	if err := db.QueryRow(`SELECT content FROM howto WHERE source=?`, source).Scan(&content); err == nil {
		return content, nil
	}
	if m, err := loadAllSources(db); err == nil {
		if s, ok := m[source]; ok && s.Tier == "personal" {
			rel := s.Howto
			if rel == "" {
				rel = filepath.Join("howto", source+".md")
			}
			if !filepath.IsAbs(rel) && !strings.Contains(rel, "..") {
				if b, err := os.ReadFile(filepath.Join(localCtxDir(), rel)); err == nil {
					return string(b), nil
				}
			}
		}
	}
	return "", fmt.Errorf("no howto for %q (ctx sources lists what exists)", source)
}

// otherSourcesFooter is one line naming the other sources available on this machine. It rides on every
// search result: OR-matching nearly always returns some weak hits, so "no results" is not a reliable cue.
func otherSourcesFooter(db *sql.DB) string {
	all, err := loadAllSources(db)
	if err != nil {
		return ""
	}
	var parts []string
	for _, n := range sortedNames(all) {
		if src := all[n]; n != "kb" && src.Available {
			parts = append(parts, n+" ("+coverage(src.Description)+")")
		}
	}
	if len(parts) == 0 {
		return ""
	}
	return "not in these cards? other sources here: " + strings.Join(parts, "; ") + ". Run ctx howto <name> first, then query that source.\n"
}

// noResultsMessage is printed when the hub has no match at all.
func noResultsMessage(db *sql.DB) string {
	return "no entries matched; try fewer or different words, or ctx search --history\n" + otherSourcesFooter(db)
}

// coverage is the short "what it covers" part of a description: up to the first '.', '(' or ' — '.
func coverage(desc string) string {
	cut := len(desc)
	for _, sep := range []string{".", " (", " — ", ";"} {
		if i := strings.Index(desc, sep); i > 0 && i < cut {
			cut = i
		}
	}
	if c := strings.TrimSpace(desc[:cut]); len(c) <= 70 {
		return c
	}
	return strings.TrimSpace(desc[:67]) + "…"
}

// loadAllSources merges the sources declared by team hubs (from the index) with personal ones. A personal entry
// never replaces a team entry, and a registered hub of the same name (a query hub) replaces a personal source.
func loadAllSources(db *sql.DB) (map[string]sourceSpec, error) {
	out := map[string]sourceSpec{}
	rows, err := db.Query(`SELECT value FROM meta WHERE key LIKE 'sources_yaml:%' ORDER BY key`)
	if err != nil {
		return nil, err
	}
	var docs []string
	for rows.Next() {
		var v string
		if rows.Scan(&v) == nil {
			docs = append(docs, v)
		}
	}
	rows.Close()
	for _, text := range docs {
		var team map[string]sourceSpec
		if err := yaml.Unmarshal([]byte(text), &team); err != nil {
			return nil, err
		}
		for n, s := range team {
			if _, taken := out[n]; !taken {
				s.Tier, s.Available = "team", available(s)
				out[n] = s
			}
		}
	}
	hubNames := map[string]bool{}
	if hr, err := db.Query(`SELECT name FROM hubs`); err == nil {
		for hr.Next() {
			var n string
			if hr.Scan(&n) == nil {
				hubNames[n] = true
			}
		}
		hr.Close()
	}
	if b, err := os.ReadFile(filepath.Join(localCtxDir(), "sources.yaml")); err == nil {
		var personal map[string]sourceSpec
		if err := yaml.Unmarshal(b, &personal); err != nil {
			return nil, fmt.Errorf("~/.config/ctx/sources.yaml: %w", err)
		}
		for n, s := range personal {
			if _, taken := out[n]; taken || hubNames[n] {
				continue
			}
			s.Tier, s.Available = "personal", available(s)
			out[n] = s
		}
	}
	return out, nil
}
