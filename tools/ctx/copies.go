package main

import (
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"regexp"
	"sort"
	"strings"
)

// A copy stamp ties linked copies of one item together (hub routing spec §4.5): "<generation ULID>:<body hash>".
// The generation is shared by every copy one apply wrote; the hash is of that copy's own body.
var copyStampRe = regexp.MustCompile(`^([0-9A-HJKMNP-TV-Z]{26}):([0-9a-f]{8})$`)

// bodyHash is the first 8 hex characters of SHA-256 over the body with every whitespace run collapsed to one
// space and the ends trimmed, so line-ending and wrapping changes made by editors do not count as edits.
func bodyHash(body string) string {
	sum := sha256.Sum256([]byte(strings.Join(strings.Fields(body), " ")))
	return hex.EncodeToString(sum[:])[:8]
}

func copyStamp(gen, body string) string { return gen + ":" + bodyHash(body) }

func parseCopyStamp(s string) (gen, hash string, ok bool) {
	m := copyStampRe.FindStringSubmatch(s)
	if m == nil {
		return "", "", false
	}
	return m[1], m[2], true
}

// mergeCopies folds linked copies (same id, stamped) into the first, best-ranked card (hub routing spec §7).
func mergeCopies(cards []Card) []Card {
	idx := map[string]int{}
	var out []Card
	for _, c := range cards {
		if c.Copy != "" {
			if i, ok := idx[c.ID]; ok {
				out[i].Also = append(out[i].Also, c.Hub)
				continue
			}
			idx[c.ID] = len(out)
		}
		out = append(out, c)
	}
	return out
}

type copyRow struct{ Hub, Key, Stamp, Body string }

// copyRows lists the stamped copies of id; team-only runs see team-visibility copies only, so drift never names
// or reflects a private hub.
func copyRows(db *sql.DB, id string, teamOnly bool) []copyRow {
	vis := ""
	if teamOnly {
		vis = " AND visibility = 'team'"
	}
	rows, err := db.Query(`SELECT hub, key, copy, body FROM entries WHERE id = ? AND COALESCE(copy,'') <> ''`+vis+` ORDER BY hub`, id)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var out []copyRow
	for rows.Next() {
		var r copyRow
		if rows.Scan(&r.Hub, &r.Key, &r.Stamp, &r.Body) == nil {
			out = append(out, r)
		}
	}
	return out
}

// copyDrift describes key's copy against its siblings: "out of date" when a sibling has a newer generation,
// "may be out of date" when a sibling's body no longer matches its own stamp (edited on its own). No dates are
// read, so clones, pulls and squash merges never flag a copy.
func copyDrift(rows []copyRow, key string) string {
	var mine string
	newest := ""
	var edited []string
	for _, r := range rows {
		gen, hash, ok := parseCopyStamp(r.Stamp)
		if !ok {
			continue
		}
		if gen > newest {
			newest = gen
		}
		if r.Key == key {
			mine = gen
			continue
		}
		if bodyHash(r.Body) != hash {
			edited = append(edited, r.Hub)
		}
	}
	switch {
	case mine == "":
		return ""
	case mine < newest:
		return "out of date: a newer copy exists"
	case len(edited) > 0:
		sort.Strings(edited)
		return "may be out of date (" + strings.Join(edited, ", ") + " copy edited)"
	}
	return ""
}

// annotateDrift sets Drift on every stamped card.
func annotateDrift(db *sql.DB, cards []Card, teamOnly bool) {
	for i := range cards {
		if cards[i].Copy != "" {
			cards[i].Drift = copyDrift(copyRows(db, cards[i].ID, teamOnly), cards[i].Key)
		}
	}
}

// copyPreference orders linked copies for ctx get: the hub the cwd is inside (3), a hub whose applies_to names
// the cwd repo (2), the main team hub (1); preferHubs gives the first two as 2 and 1.
func copyPreference(prefer map[string]int, mainHub string) map[string]int {
	out := map[string]int{}
	for k, v := range prefer {
		out[k] = v + 1
	}
	if mainHub != "" && out[mainHub] < 1 {
		out[mainHub] = 1
	}
	return out
}
