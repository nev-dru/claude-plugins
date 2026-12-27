package main

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"strings"
	"time"
	"unicode"

	"github.com/bmatcuk/doublestar/v4"
)

type searchOpts struct {
	Query, Kind, PathGlob string
	Limit                 int
	History               bool
	Scope                 scope          // repo, label, hub and visibility filters, applied in SQL before ranking
	Prefer                map[string]int // tie-break weight per hub (searchAll)
}

// Card is one search result. ID is the id within its hub (recall scoring reads it); Key is what to pass to ctx get.
type Card struct {
	Key, Hub, ID                                                              string
	Kind, Title, Summary, Scope, Display, Date, Updated, Status, SupersededBy string
	StaleDays                                                                 int    `json:",omitempty"`
	Path                                                                      string `json:",omitempty"`
	Score                                                                     float64
	Author                                                                    string   `json:",omitempty"` // who first wrote it, by the hub's git history
	EditedBy                                                                  string   `json:",omitempty"` // who last changed it
	Hidden                                                                    string   `json:",omitempty"` // hidden characters ctx took out of it
	Copy                                                                      string   `json:"-"`          // linked-copy stamp
	Also                                                                      []string `json:",omitempty"` // other hubs holding a linked copy
	Drift                                                                     string   `json:",omitempty"` // linked copy out of step
}

const cardCols = `e.key, e.hub, e.id, e.kind, e.title, e.summary, e.scope, COALESCE(e.display,''), COALESCE(e.date,''),
	COALESCE(e.updated,''), e.status, COALESCE(e.superseded_by,''), COALESCE(e.stale_days,0), COALESCE(e.path,''), COALESCE(e.copy,''),
	e.author, e.edited_by, e.hidden`

func (c *Card) fields() []any {
	return []any{&c.Key, &c.Hub, &c.ID, &c.Kind, &c.Title, &c.Summary, &c.Scope, &c.Display, &c.Date, &c.Updated,
		&c.Status, &c.SupersededBy, &c.StaleDays, &c.Path, &c.Copy,
		&c.Author, &c.EditedBy, &c.Hidden}
}

// visibleStatus: disputed and superseded notes stay visible (the card flags them) so a contradiction is seen,
// not hidden; deprecated and draft notes need --history.
const visibleStatus = "e.status IN ('active','disputed','superseded')"

// ftsQuery turns free text into an OR of quoted phrases; embedded quotes are doubled and
// terms with no letter or digit are dropped (an empty phrase is not a useful query).
func ftsQuery(text string) string {
	var terms []string
	for _, t := range strings.Fields(text) {
		if strings.IndexFunc(t, func(r rune) bool { return unicode.IsLetter(r) || unicode.IsDigit(r) }) < 0 {
			continue
		}
		terms = append(terms, `"`+strings.ReplaceAll(t, `"`, `""`)+`"`)
	}
	return strings.Join(terms, " OR ")
}

func search(db *sql.DB, o searchOpts) ([]Card, error) {
	if o.Limit <= 0 {
		o.Limit = 10
	}
	if o.Limit > 200 {
		o.Limit = 200
	}
	q := ftsQuery(o.Query)
	if q == "" {
		return nil, nil
	}
	status := visibleStatus
	if o.History {
		status = "1=1"
	}
	sc := o.Scope
	if o.Kind != "" {
		sc.Kind = o.Kind
	}
	scopeF, scopeArgs := sc.sql()
	args := append([]any{q}, scopeArgs...)
	// bm25() is computed inside a MATERIALIZED full-text CTE: FTS5 allows auxiliary functions only in a
	// query on the FTS table itself, and without MATERIALIZED the planner flattens the subquery into the
	// join ("unable to use function bm25 in the requested context"). The outer query dedupes sections
	// to one entry and keeps the best score.
	rows, err := db.Query(`WITH m AS MATERIALIZED (SELECT rowid, bm25(fts, 10.0, 5.0, 3.0, 1.0) AS score FROM fts WHERE fts MATCH ?)
		SELECT `+cardCols+`, e.applies_to, min(m.score) AS score
		FROM m JOIN sections s ON s.id = m.rowid JOIN entries e ON e.key = s.entry_key
		WHERE `+status+scopeF+` GROUP BY e.key ORDER BY score LIMIT 200`, args...)
	if err != nil {
		return nil, fmt.Errorf("search: %w", err)
	}
	defer rows.Close()
	var out []Card
	for rows.Next() {
		var c Card
		var at string
		if err := rows.Scan(append(c.fields(), &at, &c.Score)...); err != nil {
			return nil, err
		}
		if o.PathGlob != "" && !appliesToPath(at, o.PathGlob) {
			continue
		}
		out = append(out, c)
		if len(out) == o.Limit {
			break
		}
	}
	return out, rows.Err()
}

// appliesToPath reports whether any path: ref's glob matches the given relative path.
func appliesToPath(appliesJSON, rel string) bool {
	var refs []string
	json.Unmarshal([]byte(appliesJSON), &refs)
	for _, r := range refs {
		if strings.HasPrefix(r, "path:") {
			if i := strings.Index(r, "//"); i > 0 {
				if ok, _ := doublestar.Match(r[i+2:], rel); ok {
					return true
				}
			}
		}
	}
	return false
}

// cardNow is the clock for card ages; tests replace it.
var cardNow = time.Now

// renderCard: `[key] title  (kind · scope · date · age · by author)` then the summary; ⚠ after the age when the
// note is older than its kind's threshold, and a ⚠ line for hidden characters and for any status but active.
func renderCard(c Card) string {
	scope := c.Display
	if scope == "" {
		scope = c.Scope
	}
	var meta []string
	for _, m := range []string{c.Kind, scope, c.Date} {
		if m != "" {
			meta = append(meta, m)
		}
	}
	since := c.Updated
	if since == "" {
		since = c.Date
	}
	if d := ageDays(since, cardNow()); d >= 0 {
		a := ageLabel(d)
		if c.StaleDays > 0 && d > c.StaleDays {
			a += " ⚠"
		}
		meta = append(meta, a)
	}
	if by := byline(c.Author, c.EditedBy); by != "" {
		meta = append(meta, by)
	}
	also := ""
	if len(c.Also) > 0 {
		also = " · also in " + strings.Join(c.Also, ", ")
	}
	s := fmt.Sprintf("[%s] %s  (%s)%s\n%s", c.Key, c.Title, strings.Join(meta, " · "), also, c.Summary)
	if c.Hidden != "" {
		s += "\n⚠ hidden characters: " + c.Hidden + ". ctx left them out; ask the author before you rely on this note"
	}
	if c.Drift != "" {
		s += "\n⚠ " + c.Drift
	}
	if c.Status != "" && c.Status != "active" {
		s += "\n⚠ " + c.Status
		if c.SupersededBy != "" {
			s += " · superseded by " + c.SupersededBy
		}
	}
	return s
}
