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
// would match every file).
func route(db *sql.DB, files []string, repo string, sc scope) ([]string, error) {
	scopeF, args := sc.sql()
	rows, err := db.Query(`SELECT e.key, e.title, e.applies_to FROM entries e WHERE e.status='active'`+scopeF+` ORDER BY e.title`, args...)
	if err != nil {
		return nil, err
	}
	var out []string
	for rows.Next() {
		var key, title, at string
		if err := rows.Scan(&key, &title, &at); err != nil {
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
			out = append(out, fmt.Sprintf("[%s] %s → ctx get %s", key, title, key))
		}
	}
	rows.Close()
	if repo == "" {
		return out, nil
	}
	vis := ""
	if sc.TeamOnly {
		vis = " WHERE visibility = 'team'"
	}
	hr, err := db.Query(`SELECT name, COALESCE(applies_to,'[]'), notes FROM hubs` + vis + ` ORDER BY name`)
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
