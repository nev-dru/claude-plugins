// ctx/note.go
package main

import (
	"fmt"
	"time"
)

// Note is one document from any hub, in the shape the index stores. Readers produce notes; the index
// stores them; cards render them.
type Note struct {
	Hub          string              `json:"hub"`
	ID           string              `json:"id"`      // frontmatter id (managed hubs) or path relative to the hub's base (adopted)
	Adopted      bool                `json:"adopted"` // key is hub:ID (a path) instead of hub/ID
	Kind         string              `json:"kind"`
	Title        string              `json:"title"`
	Summary      string              `json:"summary"`
	Status       string              `json:"status"` // active, disputed, deprecated, draft, superseded
	Scope        string              `json:"scope"`  // grouping label: component, project, repo
	Display      string              `json:"display,omitempty"`
	Date         string              `json:"date,omitempty"`    // authored date, YYYY-MM-DD
	Updated      string              `json:"updated,omitempty"` // last change; a card's age is measured from it
	ReviewBy     string              `json:"review_by,omitempty"`
	SupersededBy string              `json:"superseded_by,omitempty"` // key of the note that replaces this one
	ContentHash  string              `json:"content_hash"`
	AppliesTo    []string            `json:"applies_to,omitempty"`
	Labels       map[string][]string `json:"labels,omitempty"`
	Sources      []string            `json:"sources,omitempty"`
	Body         string              `json:"body"`
	Author       string              `json:"author,omitempty"`    // name on the first commit of the note's file
	EditedBy     string              `json:"edited_by,omitempty"` // name on its latest commit
	Path         string              `json:"path,omitempty"`      // absolute path on disk
	StaleDays    int                 `json:"stale_days,omitempty"`
	Links        []Link              `json:"links,omitempty"` // src and dst are keys (applies_to links carry the ref)

	// markHidden sets this on the way into the index.
	Hidden string `json:"-"` // the hidden characters it held, "" when none
}

func noteKey(hub, id string, adopted bool) string {
	if adopted {
		return hub + ":" + id
	}
	return hub + "/" + id
}

func (n Note) Key() string { return noteKey(n.Hub, n.ID, n.Adopted) }

// ageDays is whole local calendar days from date (YYYY-MM-DD) to now; -1 when date is not a date.
func ageDays(date string, now time.Time) int {
	d, err := time.ParseInLocation("2006-01-02", date, time.Local)
	if err != nil {
		return -1
	}
	y, m, dd := now.In(time.Local).Date()
	return int(time.Date(y, m, dd, 0, 0, 0, 0, time.Local).Sub(d).Hours()+12) / 24
}

// noteAge is a note's age in whole days, counted from its last change and else from its date, with that date,
// and whether the age is past the note's limit. days is -1 when neither date can be read; such a note, and one
// with no limit (staleDays 0), is never past it. Cards and the pointers ctx adds unasked all ask here, so a
// pointer is marked exactly when the note's card is.
func noteAge(updated, date string, staleDays int, now time.Time) (since string, days int, past bool) {
	since = updated
	if since == "" {
		since = date
	}
	days = ageDays(since, now)
	return since, days, staleDays > 0 && days > staleDays
}

// ageLabel is a short age for a card: 5d, 3w, 4mo, 2y.
func ageLabel(days int) string {
	switch {
	case days < 14:
		return fmt.Sprintf("%dd", days)
	case days < 60:
		return fmt.Sprintf("%dw", days/7)
	case days < 730:
		return fmt.Sprintf("%dmo", days/30)
	}
	return fmt.Sprintf("%dy", days/365)
}

// Link is a typed edge between keys (related, supersedes) or from a key to an applies_to ref.
type Link struct {
	Src  string `json:"src"`
	Dst  string `json:"dst"`
	Type string `json:"type"`
}
