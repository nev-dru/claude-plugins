package main

import (
	"database/sql"
	"fmt"
	"strings"
)

// list prints titles grouped by hub and scope: the answer to "what is in the hubs", or with a scope,
// "everything about this project". Visible notes by default; all adds deprecated and draft notes.
func list(db *sql.DB, all bool, sc scope) (string, error) {
	where := "WHERE " + visibleStatus
	if all {
		where = "WHERE 1=1"
	}
	scopeF, args := sc.sql()
	rows, err := db.Query(`SELECT e.key, e.hub, e.scope, e.kind, e.status, e.title FROM entries e `+where+scopeF+
		` ORDER BY (e.visibility='team') DESC, e.hub, e.scope, e.kind, e.title`, args...)
	if err != nil {
		return "", err
	}
	defer rows.Close()
	var b strings.Builder
	cur := "\x00"
	for rows.Next() {
		var key, hub, scope, kind, status, title string
		if err := rows.Scan(&key, &hub, &scope, &kind, &status, &title); err != nil {
			return "", err
		}
		if g := hub + " · " + scope; g != cur {
			if cur != "\x00" {
				b.WriteString("\n")
			}
			fmt.Fprintf(&b, "## %s\n", g)
			cur = g
		}
		mark := ""
		if status != "active" {
			mark = " (" + status + ")"
		}
		fmt.Fprintf(&b, "- [%s] %s · %s%s\n", key, title, kind, mark)
	}
	if err := rows.Err(); err != nil {
		return "", err
	}
	if b.Len() == 0 && sc.describe() != "" {
		return "no entries for " + sc.describe() + "\n", nil
	}
	return b.String(), nil
}
