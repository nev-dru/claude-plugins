package main

import (
	"database/sql"
	"path/filepath"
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
	return privateOriginSkip(db, text, "", nil)
}

// privateOriginSkip is privateOrigin ignoring the private notes that are linked copies of the same write: same id
// and one of skipGens, the generations it was written with (a personal + team row). The id alone is never enough,
// or an update could launder a private note's id into a team hub.
func privateOriginSkip(db *sql.DB, text, skipID string, skipGens []string) (hub, key string, found bool) {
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
		if gen, _, ok := parseCopyStamp(stamp); ok && id == skipID && slices.Contains(skipGens, gen) {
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
func noteOrigin(db *sql.DB, title, summary, body, skipID string, skipGens []string) (key string, found bool) {
	for _, p := range []string{title + "\n" + body, body, summary, title} {
		if strings.TrimSpace(p) == "" {
			continue
		}
		if _, k, ok := privateOriginSkip(db, p, skipID, skipGens); ok {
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

// addsPrivate runs the private-origin check on what now adds to old, the file as its hub already holds it ("" for a
// new file or other new text). Words the hub holds are not asked about again: the user may have let them in
// earlier, and an edit that only marks a note disputed or deprecated adds none. A note is judged by its parts
// (frontmatter keys would dilute the ratios and push a short note past the short-text rule), skipping its own
// linked siblings; gens names, by note id, further generations those may carry.
func addsPrivate(db *sql.DB, old, now string, gens map[string][]string) bool {
	fm, body, ok := parseFrontmatter(now)
	if !ok {
		_, _, found := privateOrigin(db, addedText(old, now))
		return found
	}
	id := str(fm["id"])
	skip := gens[id]
	if gen, _, ok := parseCopyStamp(str(fm["copy"])); ok {
		skip = append(slices.Clip(skip), gen)
	}
	if _, found := noteOrigin(db, addedText(old, str(fm["title"])), addedText(old, str(fm["summary"])), addedText(old, body), id, skip); found {
		return true
	}
	if old == "" {
		return false
	}
	_, _, found := privateOriginSkip(db, addedText(old, now), id, skip) // an edit's other frontmatter fields too
	return found
}

// addedText is the lines of now whose words do not already stand together in old. It compares words, not lines,
// because rewriting a note's frontmatter may quote or wrap a title differently.
func addedText(old, now string) string {
	if old == "" {
		return now
	}
	have := " " + strings.Join(normWords(old), " ") + " "
	var added []string
	for _, l := range strings.Split(now, "\n") {
		if !strings.Contains(have, " "+strings.Join(normWords(l), " ")+" ") {
			added = append(added, l)
		}
	}
	return strings.Join(added, "\n")
}

// noteNames are the names a note goes by in the rest of its commit: its title and its file name, which a wikilink
// repeats.
func noteNames(path, content string) []string {
	fm, body, _ := parseFrontmatter(content)
	return []string{titleOf(fm, body, path), strings.TrimSuffix(filepath.Base(path), ".md")}
}

// withoutNames is a commit message, or what an append file gained, as the private-origin check reads it: its words
// without the names of the notes in the same commit and without the trailer a yes adds. Those titles are judged in
// their notes. Passing the whole text instead would let a private title nobody accepted ride along, and leaving
// the names in would hide it, because the check weighs copied words against the length of the text. Names under 4
// words stay: the check never judges so few, and cutting them would break up other titles that use the same words.
func withoutNames(text string, names []string) string {
	if len(names) == 0 {
		return text
	}
	words := normWords(strings.ReplaceAll(text, widenTrailer, ""))
	cut := make([]bool, len(words))
	for _, name := range names {
		n := normWords(name)
		if len(n) < 4 {
			continue
		}
		for i := 0; i+len(n) <= len(words); i++ {
			if slices.Equal(words[i:i+len(n)], n) {
				for j := range n {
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
