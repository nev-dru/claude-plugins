package main

import (
	"database/sql"
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
)

// teamOnly is set for unattended runs (the session-close review): only team-visibility hubs are visible.
// CTX_NO_PERSONAL is the older name for the same switch.
func teamOnly() bool {
	return os.Getenv("CTX_VISIBILITY") == "team" || os.Getenv("CTX_NO_PERSONAL") != ""
}

// frontmatter reads the YAML header of a markdown file (empty map when there is none).
func frontmatter(path string) (map[string]any, string) {
	b, err := os.ReadFile(path)
	if err != nil {
		return map[string]any{}, ""
	}
	return frontmatterFromString(string(b))
}

func frontmatterFromString(s string) (map[string]any, string) {
	fm := map[string]any{}
	if strings.HasPrefix(s, "---\n") {
		if end := strings.Index(s[4:], "\n---"); end >= 0 {
			yaml.Unmarshal([]byte(s[4:4+end]), &fm)
			return fm, strings.TrimPrefix(s[4+end+4:], "\n")
		}
	}
	return fm, s
}

func str(v any) string {
	if s, ok := v.(string); ok {
		return s
	}
	return ""
}

func firstLine(s string) string {
	for _, l := range strings.Split(s, "\n") {
		if l = strings.TrimSpace(strings.TrimLeft(l, "#-* ")); l != "" {
			if len(l) > 200 {
				l = l[:197] + "…"
			}
			return l
		}
	}
	return ""
}

// localLocation says where a hub project lives on this machine, from the personal project map.
func localLocation(sources []string) string {
	want := map[string]string{}
	for _, s := range sources {
		if strings.Contains(s, "github.com") || strings.Contains(s, "gitlab") {
			want[normalizeRemote(s)] = s
		}
	}
	if len(want) == 0 {
		return ""
	}
	files, _ := filepath.Glob(filepath.Join(localDir(), "projects", "*.md"))
	for _, f := range files {
		fm, _ := frontmatter(f)
		if _, ok := want[normalizeRemote(str(fm["remote"]))]; ok && str(fm["remote"]) != "" {
			return "On this machine: " + str(fm["path"])
		}
	}
	for _, url := range want {
		return "Not cloned on this machine: git clone " + url
	}
	return ""
}

// hubProjectLocation adds "On this machine: …" or "Not cloned: git clone …" to a project entry.
func hubProjectLocation(db *sql.DB, key string) string {
	var kind, src string
	if db.QueryRow(`SELECT kind, COALESCE(sources,'[]') FROM entries WHERE key=?`, key).Scan(&kind, &src) != nil || kind != "project" {
		return ""
	}
	var list []string
	json.Unmarshal([]byte(src), &list)
	return localLocation(list)
}

var docsDirRe = regexp.MustCompile(`/docs/(?:superpowers/)?(research|specs|plans)/`)
var datePrefixRe = regexp.MustCompile(`^(\d{4}-\d{2}-\d{2})`)

// research older than this is flagged: tools, APIs and prices change.
const researchStaleDays = 90

// docsKind classifies a file under a repo's docs/research, docs/specs or docs/plans.
func docsKind(path string) string {
	m := docsDirRe.FindStringSubmatch(path)
	if m == nil {
		return ""
	}
	return map[string]string{"research": "research", "specs": "spec", "plans": "plan"}[m[1]]
}

func dateOf(v any) string {
	switch t := v.(type) {
	case time.Time:
		return t.Format("2006-01-02")
	case string:
		if m := datePrefixRe.FindString(t); m != "" {
			return m
		}
	}
	return ""
}
