package main

import (
	"database/sql"
	"fmt"
	"path/filepath"
	"sort"
	"strings"
)

func approxTokens(s string) int { return (len(s) + 3) / 4 }

func truncate(s string, maxTokens int) string {
	if maxTokens <= 0 || approxTokens(s) <= maxTokens {
		return s
	}
	cut := maxTokens * 4
	if cut > len(s) {
		cut = len(s)
	}
	return s[:cut] + fmt.Sprintf("\n[truncated at %d tokens; use --section or raise --max-tokens]", maxTokens)
}

func loadCard(db *sql.DB, key string) (Card, string, error) {
	var c Card
	var body string
	err := db.QueryRow(`SELECT `+cardCols+`, e.body FROM entries e WHERE e.key=?`, key).Scan(append(c.fields(), &body)...)
	if err == sql.ErrNoRows {
		return c, "", fmt.Errorf("no entry %s", key)
	}
	return c, body, err
}

// resolveKey turns a reference into an entry key: a key (hub/ID or hub:path), an absolute file path, or an id
// that is unique across hubs. With teamOnly, notes in private hubs do not resolve.
func resolveKey(db *sql.DB, ref string, teamOnly bool) (string, error) {
	vis := ""
	if teamOnly {
		vis = " AND visibility = 'team'"
	}
	var key string
	if db.QueryRow(`SELECT key FROM entries WHERE key = ?`+vis, ref).Scan(&key) == nil {
		return key, nil
	}
	if filepath.IsAbs(ref) {
		if db.QueryRow(`SELECT key FROM entries WHERE path = ?`+vis, filepath.Clean(ref)).Scan(&key) == nil {
			return key, nil
		}
	} else {
		rows, err := db.Query(`SELECT key FROM entries WHERE id = ?`+vis+` ORDER BY key`, ref)
		if err != nil {
			return "", err
		}
		var keys []string
		for rows.Next() {
			var k string
			if rows.Scan(&k) == nil {
				keys = append(keys, k)
			}
		}
		rows.Close()
		if len(keys) == 1 {
			return keys[0], nil
		}
		if len(keys) > 1 {
			return "", fmt.Errorf("%s is in several hubs: %s (use the full key)", ref, strings.Join(keys, ", "))
		}
	}
	if teamOnly {
		var n int
		db.QueryRow(`SELECT count(*) FROM entries WHERE key = ? OR id = ? OR path = ?`, ref, ref, ref).Scan(&n)
		if n > 0 {
			return "", fmt.Errorf("%s is in a private hub, which this run cannot read", ref)
		}
	}
	return "", fmt.Errorf("no entry %s", ref)
}

func get(db *sql.DB, ref, section string, full bool, maxTokens int, teamOnly bool) (string, error) {
	return getCopy(db, ref, section, full, maxTokens, teamOnly, nil)
}

// getCopy reads a note; when a bare id names linked copies in several hubs it reads the preferred copy and
// lists the others (hub routing spec §7).
func getCopy(db *sql.DB, ref, section string, full bool, maxTokens int, teamOnly bool, prefer map[string]int) (string, error) {
	key, others, err := resolveCopies(db, ref, teamOnly, prefer)
	if err != nil {
		return "", err
	}
	c, body, err := loadCard(db, key)
	if err != nil {
		return "", err
	}
	if c.Copy != "" {
		c.Drift = copyDrift(copyRows(db, c.ID, teamOnly), c.Key)
	}
	out := renderCard(c)
	if len(others) > 0 {
		out += "\nAlso in: " + strings.Join(others, ", ")
	}
	if c.SupersededBy != "" {
		out += fmt.Sprintf("\nThis entry is superseded by %s. Read that one instead: ctx get %s", c.SupersededBy, c.SupersededBy)
	}
	secs := splitSections(body)
	var names []string
	for _, s := range secs {
		if s.heading != "" {
			names = append(names, s.heading)
		}
	}
	switch {
	case full || len(names) == 0: // a note without headings is short enough to show whole
		out += "\n\n" + body
	case section != "":
		found := false
		for _, s := range secs {
			if strings.EqualFold(s.heading, section) {
				out += "\n\n## " + s.heading + "\n" + s.text
				found = true
			}
		}
		if !found {
			return "", fmt.Errorf("no section %q in %s", section, key)
		}
	default:
		out += "\nContents: " + strings.Join(names, ", ") + "\n(ctx get " + key + " --section <name> | --full)"
	}
	if line := hubProjectLocation(db, key); line != "" {
		out += "\n" + line
	}
	return truncate(out, maxTokens), nil
}

// resolveCopies is resolveKey, except that a bare id held by stamped copies in several hubs resolves to the
// preferred one (highest weight, then hub name) and returns the other keys.
func resolveCopies(db *sql.DB, ref string, teamOnly bool, prefer map[string]int) (string, []string, error) {
	key, err := resolveKey(db, ref, teamOnly)
	if err == nil || !strings.Contains(err.Error(), "is in several hubs") {
		return key, nil, err
	}
	vis := ""
	if teamOnly {
		vis = " AND visibility = 'team'"
	}
	rows, qerr := db.Query(`SELECT hub, key, COALESCE(copy,'') FROM entries WHERE id = ?`+vis+` ORDER BY hub`, ref)
	if qerr != nil {
		return "", nil, err
	}
	defer rows.Close()
	type cand struct{ hub, key string }
	var cands []cand
	for rows.Next() {
		var c cand
		var stamp string
		if rows.Scan(&c.hub, &c.key, &stamp) != nil {
			continue
		}
		if stamp == "" {
			return "", nil, err // not all linked copies: keep the ambiguity error
		}
		cands = append(cands, c)
	}
	sort.SliceStable(cands, func(i, j int) bool { return prefer[cands[i].hub] > prefer[cands[j].hub] })
	var others []string
	for _, c := range cands[1:] {
		others = append(others, c.key)
	}
	return cands[0].key, others, nil
}

func related(db *sql.DB, ref string, teamOnly bool) ([]string, error) {
	key, err := resolveKey(db, ref, teamOnly)
	if err != nil {
		return nil, err
	}
	rows, err := db.Query(`SELECT l.type, l.dst, COALESCE(e.title,''), 'out' FROM links l LEFT JOIN entries e ON e.key=l.dst WHERE l.src=?
		UNION ALL SELECT l.type, l.src, COALESCE(e.title,''), 'in' FROM links l LEFT JOIN entries e ON e.key=l.src WHERE l.dst=?`, key, key)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []string
	for rows.Next() {
		var typ, other, title, dir string
		if err := rows.Scan(&typ, &other, &title, &dir); err != nil {
			return nil, err
		}
		if typ == "applies_to" {
			continue
		}
		if dir == "in" {
			if typ == "supersedes" {
				typ = "superseded_by"
			} else {
				typ += "_by"
			}
		}
		out = append(out, fmt.Sprintf("%s: %s %s", typ, other, title))
	}
	return out, rows.Err()
}
