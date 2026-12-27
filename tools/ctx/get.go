package main

import (
	"database/sql"
	"fmt"
	"path/filepath"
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
// that is unique across hubs.
func resolveKey(db *sql.DB, ref string) (string, error) {
	var key string
	if db.QueryRow(`SELECT key FROM entries WHERE key = ?`, ref).Scan(&key) == nil {
		return key, nil
	}
	if filepath.IsAbs(ref) {
		if db.QueryRow(`SELECT key FROM entries WHERE path = ?`, filepath.Clean(ref)).Scan(&key) == nil {
			return key, nil
		}
	} else {
		rows, err := db.Query(`SELECT key FROM entries WHERE id = ? ORDER BY key`, ref)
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
	return "", fmt.Errorf("no entry %s", ref)
}

func get(db *sql.DB, ref, section string, full bool, maxTokens int) (string, error) {
	key, err := resolveKey(db, ref)
	if err != nil {
		return "", err
	}
	c, body, err := loadCard(db, key)
	if err != nil {
		return "", err
	}
	out := renderCard(c)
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

func related(db *sql.DB, ref string) ([]string, error) {
	key, err := resolveKey(db, ref)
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
