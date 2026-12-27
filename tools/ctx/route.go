package main

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"strings"

	"github.com/bmatcuk/doublestar/v4"
)

// route returns one pointer line per active note whose path: glob matches any of the files, then one line per
// hub whose HUB.md applies_to names the current repo. repo: and component: refs on notes never route (they
// would match every file). A note that held hidden characters never routes: the mod puts these lines into a
// session unasked, and someone took care that a reviewer would not see part of that note.
func route(db *sql.DB, files []string, repo string) ([]string, error) {
	rows, err := db.Query(`SELECT e.key, e.title, e.applies_to, e.author, e.edited_by FROM entries e WHERE e.status='active' AND e.hidden='' ORDER BY e.title`)
	if err != nil {
		return nil, err
	}
	var out []string
	for rows.Next() {
		var key, title, at, author, editedBy string
		if err := rows.Scan(&key, &title, &at, &author, &editedBy); err != nil {
			rows.Close()
			return nil, err
		}
		var refs []string
		json.Unmarshal([]byte(at), &refs)
		hit := false
		for _, r := range refs {
			i := strings.Index(r, "//")
			if !strings.HasPrefix(r, "path:") || i < 0 {
				continue
			}
			for _, f := range files {
				if ok, _ := doublestar.Match(r[i+2:], strings.TrimPrefix(f, "./")); ok {
					hit = true
					break
				}
			}
			if hit {
				break
			}
		}
		if hit {
			by := byline(author, editedBy)
			if by != "" {
				by = "  (" + by + ")"
			}
			out = append(out, fmt.Sprintf("[%s] %s%s → ctx get %s", key, title, by, key))
		}
	}
	rows.Close()
	if repo == "" {
		return out, nil
	}
	hr, err := db.Query(`SELECT name, COALESCE(applies_to,'[]'), notes FROM hubs ORDER BY name`)
	if err != nil {
		return out, nil
	}
	defer hr.Close()
	for hr.Next() {
		var name, at string
		var n int
		if hr.Scan(&name, &at, &n) != nil {
			continue
		}
		var refs []string
		json.Unmarshal([]byte(at), &refs)
		for _, r := range refs {
			if r == "repo:"+repo {
				out = append(out, fmt.Sprintf("Hub %s covers this repo (%d notes) → ctx search --hub %s \"<question>\"", name, n, name))
				break
			}
		}
	}
	return out, nil
}
