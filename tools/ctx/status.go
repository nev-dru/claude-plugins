package main

import (
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

type statusData struct {
	BuildID      string         `json:"build_id"`
	BuiltAt      string         `json:"built_at"`
	CorpusSHA    string         `json:"corpus_sha"`
	DocCount     int            `json:"doc_count"`
	Active       int            `json:"active"` // team-visibility hubs
	Scopes       map[string]int `json:"scopes"` // team-visibility hubs
	IndexAgeDays int            `json:"index_age_days"`
	ReviewDue    int            `json:"review_due"` // team-visibility hubs
	ReviewDueIDs []string       `json:"review_due_ids"`
	MemoryPath   string         `json:"memory_path"`
	MemoryLines  int            `json:"memory_lines"`
	Sources      []otherSource  `json:"sources"`
	Hubs         []hubStatus    `json:"hubs"`
	EntriesHash  string         `json:"entries_hash"` // fingerprint of team-visibility hubs' active entries; unchanged by code-only releases
	L1Tokens     int            `json:"l1_tokens"`    // standing instruction files in the repo, ≈ bytes/2.5
	L2Rules      int            `json:"l2_rules"`     // .claude/rules/*.md files (path-triggered)
	// Personal instruction files and the personal layer.
	LocalClaudeTokens  int    `json:"local_claude_tokens"`  // this repo's CLAUDE.local.md
	GlobalClaudeTokens int    `json:"global_claude_tokens"` // ~/.claude/CLAUDE.md
	PersonalEntries    int    `json:"personal_entries"`
	PersonalProjects   int    `json:"personal_projects"`
	MainHub            string `json:"main_hub,omitempty"`
	DefaultHub         string `json:"default_hub,omitempty"`
}

func fileTokens(p string) int {
	if st, err := os.Stat(p); err == nil && !st.IsDir() {
		return int((st.Size()*2 + 4) / 5)
	}
	return 0
}

// layerSizes measures the repo's L1 (AGENTS.md, CLAUDE.md, CLAUDE.local.md, .claude/CLAUDE.md) and L2 (rule files).
func layerSizes(cwd string) (l1Tokens, l2Rules int) {
	for _, f := range []string{"AGENTS.md", "CLAUDE.md", filepath.Join(".claude", "CLAUDE.md")} {
		if st, err := os.Stat(filepath.Join(cwd, f)); err == nil && !st.IsDir() {
			// Calibrated on one repository: /context reported AGENTS.md 8,944 B as 3.6k tokens (≈2.5 B/token).
			l1Tokens += int((st.Size()*2 + 4) / 5)
		}
	}
	if ents, err := os.ReadDir(filepath.Join(cwd, ".claude", "rules")); err == nil {
		for _, e := range ents {
			if !e.IsDir() && strings.HasSuffix(e.Name(), ".md") {
				l2Rules++
			}
		}
	}
	return
}

// otherSource is an available source besides the hub itself, for the mod's session pointer.
type otherSource struct {
	Name        string `json:"name"`
	Tier        string `json:"tier"`
	Description string `json:"description"`
	Command     string `json:"command,omitempty"` // the binary that queries it, so the mod can see it being used
	Match       string `json:"match,omitempty"`
}

var slugRe = regexp.MustCompile(`[^A-Za-z0-9]`)

// memoryFile is Claude Code's project memory for cwd: ~/.claude/projects/<slug>/memory/MEMORY.md,
// where the slug replaces every non-alphanumeric character of the path with '-'.
func memoryFile(cwd string) (string, int) {
	home, _ := os.UserHomeDir()
	slug := slugRe.ReplaceAllString(strings.TrimSuffix(cwd, "/"), "-")
	p := filepath.Join(home, ".claude", "projects", slug, "memory", "MEMORY.md")
	b, err := os.ReadFile(p)
	if err != nil {
		return p, 0
	}
	return p, len(strings.Split(strings.TrimRight(string(b), "\n"), "\n"))
}

// hubStatus is one hub for ctx status --json (the mod's pointer and pane).
type hubStatus struct {
	Name        string          `json:"name"`
	Visibility  string          `json:"visibility"`
	Mode        string          `json:"mode"`
	Format      string          `json:"format"`
	Notes       int             `json:"notes"`
	Active      int             `json:"active"`
	Scopes      map[string]int  `json:"scopes"`
	State       string          `json:"state"`
	LastSync    string          `json:"last_sync,omitempty"`
	Skipped     int             `json:"skipped"`
	Warning     string          `json:"warning,omitempty"`
	EntriesHash string          `json:"entries_hash"`
	Description string          `json:"description,omitempty"`
	AppliesTo   []string        `json:"applies_to,omitempty"`
	Pending     int             `json:"pending,omitempty"`   // commits kept under refs/ctx/pending or refs/ctx/request (managed clones)
	Unpushed    int             `json:"unpushed,omitempty"`  // commits ahead of upstream (the user's checkout)
	Requested   int             `json:"requested,omitempty"` // of those, the commits that wait in a request
	Drifted     int             `json:"drifted,omitempty"`   // linked copies out of step
	Waiting     []waitingCommit `json:"waiting,omitempty"`   // each pending or unpushed commit: why it waits, what clears it
}

func hubStatuses(db *sql.DB) []hubStatus {
	out := []hubStatus{}
	rows, err := db.Query(`SELECT name, visibility, mode, format, notes, state, COALESCE(last_sync,''), skipped, COALESCE(warning,''),
		COALESCE(entries_hash,''), COALESCE(description,''), COALESCE(applies_to,'[]') FROM hubs
		ORDER BY (visibility='team') DESC, name`)
	if err != nil {
		return out
	}
	for rows.Next() {
		var h hubStatus
		var at string
		if rows.Scan(&h.Name, &h.Visibility, &h.Mode, &h.Format, &h.Notes, &h.State, &h.LastSync, &h.Skipped, &h.Warning, &h.EntriesHash, &h.Description, &at) == nil {
			json.Unmarshal([]byte(at), &h.AppliesTo)
			h.Scopes = map[string]int{}
			if h.Format == "query" {
				if st, msg := readQueryState(h.Name); st != "" {
					h.State, h.Warning = st, msg
				}
			}
			out = append(out, h)
		}
	}
	rows.Close()
	for i := range out {
		r, err := db.Query(`SELECT scope, count(*) FROM entries WHERE hub=? AND status='active' GROUP BY scope`, out[i].Name)
		if err != nil {
			continue
		}
		for r.Next() {
			var sc string
			var n int
			if r.Scan(&sc, &n) == nil {
				out[i].Scopes[sc] = n
				out[i].Active += n
			}
		}
		r.Close()
	}
	return out
}

func status(db *sql.DB, m *Manifest, now time.Time, cwd string) statusData {
	s := statusData{BuildID: m.BuildID, BuiltAt: m.BuiltAt, CorpusSHA: m.CorpusSHA, ReviewDueIDs: []string{}}
	if len(m.Shards) > 0 {
		s.DocCount = m.Shards[0].DocCount
	}
	if t, err := time.Parse(time.RFC3339, m.BuiltAt); err == nil {
		s.IndexAgeDays = int(now.Sub(t).Hours() / 24)
	}
	rows, err := db.Query(`SELECT id FROM entries WHERE status IN ('active','disputed') AND visibility='team' AND review_by < ? ORDER BY review_by`, now.Format("2006-01-02"))
	if err == nil {
		defer rows.Close()
		for rows.Next() {
			var id string
			if rows.Scan(&id) == nil {
				s.ReviewDueIDs = append(s.ReviewDueIDs, id)
			}
		}
	}
	s.ReviewDue = len(s.ReviewDueIDs)
	s.Scopes = map[string]int{}
	if rows, err := db.Query(`SELECT scope, count(*) FROM entries WHERE status='active' AND visibility='team' GROUP BY scope`); err == nil {
		defer rows.Close()
		for rows.Next() {
			var scope string
			var n int
			if rows.Scan(&scope, &n) == nil {
				s.Scopes[scope] = n
				s.Active += n
			}
		}
	}
	s.MemoryPath, s.MemoryLines = memoryFile(cwd)
	if rows, err := db.Query(`SELECT key, status, content_hash FROM entries WHERE status IN ('active','disputed') AND visibility='team' ORDER BY key`); err == nil {
		h := sha256.New()
		for rows.Next() {
			var id, st, ch string
			if rows.Scan(&id, &st, &ch) == nil {
				fmt.Fprintf(h, "%s %s %s\n", id, st, ch)
			}
		}
		rows.Close()
		s.EntriesHash = hex.EncodeToString(h.Sum(nil))[:16]
	}
	s.L1Tokens, s.L2Rules = layerSizes(cwd)
	home, _ := os.UserHomeDir()
	s.LocalClaudeTokens = fileTokens(filepath.Join(cwd, "CLAUDE.local.md"))
	s.GlobalClaudeTokens = fileTokens(filepath.Join(home, ".claude", "CLAUDE.md"))
	db.QueryRow(`SELECT COALESCE(SUM(e.kind<>'project'),0), COALESCE(SUM(e.kind='project'),0) FROM entries e
		JOIN hubs h ON h.name = e.hub WHERE h.format = 'builtin:ctx-personal'`).Scan(&s.PersonalEntries, &s.PersonalProjects)
	s.Hubs = hubStatuses(db)
	hubsList := registeredHubs()
	s.MainHub = mainTeamHub(hubsList)
	s.DefaultHub, _ = defaultHub(hubsList, loadRegistryExtras().DefaultHub)
	drift := driftCounts(db)
	for i := range s.Hubs {
		s.Hubs[i].Drifted = drift[s.Hubs[i].Name]
		for _, h := range hubsList {
			if h.Name != s.Hubs[i].Name || h.Mode != "editable" || h.Git == "" || !isClone(h.Root()) {
				continue
			}
			if h.Path == "" {
				s.Hubs[i].Pending = pendingCount(h, h.Root())
			} else {
				s.Hubs[i].Unpushed = unpushedCount(h)
			}
			if s.Hubs[i].Pending+s.Hubs[i].Unpushed == 0 {
				continue
			}
			for _, w := range waitingCommits(h) {
				w.Conflicts = nil // the texts stay in ctx pending --json: the mod reads this on every prompt
				s.Hubs[i].Waiting = append(s.Hubs[i].Waiting, w)
				if w.Reason == "request" || w.Reason == "request-conflict" {
					s.Hubs[i].Requested++
				}
			}
			// A pending ref can hold more than one commit, and the lines below name each one.
			if n := len(s.Hubs[i].Waiting); n > 0 && h.Path == "" {
				s.Hubs[i].Pending = n
			}
		}
	}
	s.Sources = []otherSource{}
	if all, err := loadAllSources(db); err == nil {
		for _, n := range sortedNames(all) {
			src := all[n]
			if n == "kb" || src.Kind == "index" && src.Tier == "team" || !src.Available {
				continue
			}
			s.Sources = append(s.Sources, otherSource{Name: n, Tier: src.Tier, Description: src.Description, Command: src.Requires, Match: src.Match})
		}
	}
	return s
}

func statusErrorJSON(msg string) []byte {
	b, _ := json.Marshal(map[string]string{"error": msg})
	return append(b, '\n')
}

// pendingCount counts the refs that keep commits for a managed clone's hub: refs/ctx/pending/<hub>/ (spec §5.4)
// and refs/ctx/request/<hub>/.
func pendingCount(h Hub, root string) int {
	out, err := gitCmd(root, "for-each-ref", "--format=%(refname)", "refs/ctx/pending/"+h.Name+"/", requestRefs(h.Name))
	if err != nil || out == "" {
		return 0
	}
	return len(strings.Split(out, "\n"))
}

// unpushedCount counts the commits the user's checkout holds for the hub that the host does not have.
func unpushedCount(h Hub) int {
	out, err := gitCmd(h.Root(), "rev-list", "--count", ownAhead(h))
	if err != nil {
		return 0
	}
	n, _ := strconv.Atoi(strings.TrimSpace(out))
	return n
}

// driftCounts counts, per hub, linked copies that are out of step.
func driftCounts(db *sql.DB) map[string]int {
	out := map[string]int{}
	rows, err := db.Query(`SELECT DISTINCT id FROM entries WHERE COALESCE(copy,'') <> ''`)
	if err != nil {
		return out
	}
	var ids []string
	for rows.Next() {
		var id string
		if rows.Scan(&id) == nil {
			ids = append(ids, id)
		}
	}
	rows.Close()
	for _, id := range ids {
		cr := copyRows(db, id)
		for _, r := range cr {
			if copyDrift(cr, r.Key) != "" {
				out[r.Hub]++
			}
		}
	}
	return out
}

// waitingLines are the text-status lines for hubs with commits waiting to push or linked copies out of step.
// Under a hub's count comes each commit with why it waits and what clears it; a count with no such list names
// the command that pushes.
func waitingLines(s statusData) []string {
	var out []string
	for _, h := range s.Hubs {
		hint := " (ctx-promote push " + h.Name + ")"
		switch {
		case len(h.Waiting) > 0:
			out = append(out, waitingHead(h.Name, h.Unpushed > 0, h.Waiting))
		case h.Pending > 0:
			out = append(out, h.Name+": "+countOf(h.Pending, "commit pending", "commits pending")+hint)
		case h.Unpushed > 0:
			out = append(out, h.Name+": "+countOf(h.Unpushed, "commit not pushed", "commits not pushed")+hint)
		}
		out = append(out, waitingText(h.Waiting)...)
		if h.Drifted > 0 {
			out = append(out, h.Name+": "+countOf(h.Drifted, "linked copy out of step", "linked copies out of step"))
		}
	}
	return out
}
