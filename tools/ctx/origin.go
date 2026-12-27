package main

import (
	"database/sql"
	"slices"
	"strings"
	"unicode"
)

// normWords lower-cases text and splits it on everything that is not a letter or digit.
func normWords(s string) []string {
	return strings.FieldsFunc(strings.ToLower(s), func(r rune) bool { return !unicode.IsLetter(r) && !unicode.IsDigit(r) })
}

func shingles(w []string, n int) map[string]bool {
	out := map[string]bool{}
	if len(w) < n {
		if len(w) > 0 {
			out[strings.Join(w, " ")] = true
		}
		return out
	}
	for i := 0; i+n <= len(w); i++ {
		out[strings.Join(w[i:i+n], " ")] = true
	}
	return out
}

func overlap(a, b map[string]bool) int {
	n := 0
	for s := range a {
		if b[s] {
			n++
		}
	}
	return n
}

// privateOrigin finds a private note whose text the given text copies (hub routing spec §6.3): half of the
// text's 5-word shingles are in the note, or half of a note's (10+ words) are in the text, or a short text
// (4–19 words) appears whole in the note.
func privateOrigin(db *sql.DB, text string) (hub, key string, found bool) {
	return privateOriginSkip(db, text, "", "")
}

// privateOriginSkip is privateOrigin ignoring the private notes that are linked copies of the same write: same id
// and same generation (a personal + team row). The id alone is never enough, or an update could launder a private
// note's id into a team hub.
func privateOriginSkip(db *sql.DB, text, skipID, skipGen string) (hub, key string, found bool) {
	if db == nil {
		return "", "", false
	}
	words := normWords(text)
	if len(words) == 0 {
		return "", "", false
	}
	own := shingles(words, 5)
	phrase := " " + strings.Join(words, " ") + " "
	rows, err := db.Query(`SELECT hub, key, id, COALESCE(copy,''), title, body FROM entries WHERE visibility = 'private'`)
	if err != nil {
		return "", "", false
	}
	defer rows.Close()
	for rows.Next() {
		var h, k, id, stamp, title, body string
		if rows.Scan(&h, &k, &id, &stamp, &title, &body) != nil {
			continue
		}
		if skipGen != "" && id == skipID && strings.HasPrefix(stamp, skipGen+":") {
			continue
		}
		nw := normWords(title + " " + body)
		ns := shingles(nw, 5)
		switch {
		case len(words) >= 5 && overlap(own, ns)*2 >= len(own):
			return h, k, true
		case len(nw) >= 10 && overlap(ns, own)*2 >= len(ns):
			return h, k, true
		case len(words) >= 4 && len(words) < 20 && strings.Contains(" "+strings.Join(nw, " ")+" ", phrase):
			return h, k, true
		}
	}
	return "", "", false
}

// noteOrigin runs the private-origin check on a note's parts. ctx place signals (the promote list), apply and
// ctx scan all judge a row here: a row one of them passes and another refuses would reach the user as a refusal
// the list never flagged. Each part is judged alone as well as together, because a long body hides a copied title.
func noteOrigin(db *sql.DB, title, summary, body, skipID, skipGen string) (key string, found bool) {
	for _, p := range []string{title + "\n" + body, body, summary, title} {
		if strings.TrimSpace(p) == "" {
			continue
		}
		if _, k, ok := privateOriginSkip(db, p, skipID, skipGen); ok {
			return k, true
		}
	}
	return "", false
}

// namesPrivateHub: origin is a note key (hub/id or hub:path) in one of the private hubs.
func namesPrivateHub(hubs []Hub, origin string) bool {
	if i := strings.IndexAny(origin, "/:"); i > 0 {
		for _, h := range hubs {
			if h.Name == origin[:i] && h.Visibility != "team" {
				return true
			}
		}
	}
	return false
}

// copyOrigin runs the private-origin check on a note file as written, by its parts (frontmatter keys would dilute
// the ratios and push a short note past the short-text rule), skipping the note's own linked siblings. Text
// without frontmatter is checked whole.
func copyOrigin(db *sql.DB, content string) bool {
	fm, body, ok := parseFrontmatter(content)
	if !ok {
		_, _, found := privateOrigin(db, content)
		return found
	}
	id := str(fm["id"])
	gen, _, _ := parseCopyStamp(str(fm["copy"]))
	_, found := noteOrigin(db, str(fm["title"]), str(fm["summary"]), body, id, gen)
	return found
}

// withoutTitles is a commit message as the private-origin check reads it: its words without the titles the user
// accepted into a team hub and without the trailer their yes adds. Passing the whole message instead would let a
// private title nobody accepted ride along, and leaving the accepted words in would hide it, because the check
// weighs copied words against the length of the text. Titles under 4 words stay: the check never judges so few,
// and cutting them would break up other titles that use the same words.
func withoutTitles(msg string, titles []string) string {
	if len(titles) == 0 {
		return msg
	}
	words := normWords(strings.ReplaceAll(msg, widenTrailer, ""))
	cut := make([]bool, len(words))
	for _, title := range titles {
		t := normWords(title)
		if len(t) < 4 {
			continue
		}
		for i := 0; i+len(t) <= len(words); i++ {
			if slices.Equal(words[i:i+len(t)], t) {
				for j := range t {
					cut[i+j] = true
				}
			}
		}
	}
	var rest []string
	for i, w := range words {
		if !cut[i] {
			rest = append(rest, w)
		}
	}
	return strings.Join(rest, " ")
}
