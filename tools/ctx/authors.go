package main

import (
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"unicode"
)

// fileHistory is what git recorded for one file: the dates and author names of its first and latest commits.
type fileHistory struct{ created, updated, first, last string }

// inGit says whether dir is inside a git checkout, without starting git: a sync check asks it on every prompt.
func inGit(dir string) bool {
	for dir != "" {
		if isClone(dir) {
			return true
		}
		up := filepath.Dir(dir)
		if up == dir {
			return false
		}
		dir = up
	}
	return false
}

// hasHistory: the hub is one folder of notes under git. Claude memory and repo docs gather files from many
// places, so they have no hub history to read.
func hasHistory(h Hub) bool {
	return h.Format != "builtin:claude-memory" && h.Format != "builtin:repo-docs" && inGit(h.Root())
}

// gitHistory maps each file under root (path relative to root) to its history, from one git log. A file moved
// without a change keeps the history of its old name. -M100% finds such moves by blob id alone: a hub is cloned
// without old blobs, and a looser match would download them one by one.
func gitHistory(root string) map[string]fileHistory {
	out := map[string]fileHistory{}
	text, err := gitText(root, "-c", "core.quotePath=false", "log", "--no-show-signature", "--no-ext-diff", "--no-color",
		"--relative", "--name-status", "-M100%", "--format=%x00%cs%x00%an", "--", ".")
	if err != nil {
		return out
	}
	now := map[string]string{} // an older name → the file's name today
	date, author := "", ""
	for _, line := range strings.Split(text, "\n") {
		if strings.HasPrefix(line, "\x00") {
			date, author, _ = strings.Cut(line[1:], "\x00")
			author = authorName(author)
			continue
		}
		f := strings.Split(line, "\t")
		if len(f) < 2 {
			continue
		}
		path := unquoteGit(f[len(f)-1])
		if to, ok := now[path]; ok {
			path = to
		}
		h := out[path]
		if h.updated == "" { // the log is newest first
			h.updated, h.last = date, author
		}
		h.created, h.first = date, author
		out[path] = h
		if strings.HasPrefix(f[0], "R") && len(f) == 3 {
			now[unquoteGit(f[1])] = path
		}
	}
	return out
}

// unquoteGit undoes the C quoting git puts around a path holding a quote, a backslash or a control character.
func unquoteGit(p string) string {
	if strings.HasPrefix(p, `"`) {
		if s, err := strconv.Unquote(p); err == nil {
			return s
		}
	}
	return p
}

var emailRe = regexp.MustCompile(`<?[^\s<>@]+@[^\s<>@]+>?`)

// authorName is a commit's author name fit for a card: one short line, with nothing hidden and no email address,
// which some people set as their git name. "" when nothing is left. The name is whatever the committer typed.
func authorName(s string) string {
	s = strings.Map(func(r rune) rune {
		if unicode.IsControl(r) {
			return ' '
		}
		return r
	}, withoutHidden(s))
	return clip(strings.Join(strings.Fields(emailRe.ReplaceAllString(s, " ")), " "), 60)
}

// setAuthors gives each note under root the names its history holds; a note never committed keeps none.
func setAuthors(notes []Note, root string, history map[string]fileHistory) {
	for i := range notes {
		if rel, err := filepath.Rel(root, notes[i].Path); err == nil {
			h := history[filepath.ToSlash(rel)]
			notes[i].Author, notes[i].EditedBy = h.first, h.last
		}
	}
}

// byline names who wrote a note, and who last changed it when that is someone else.
func byline(first, last string) string {
	switch {
	case first == "" && last == "":
		return ""
	case first == "":
		return "edited by " + last
	case last == "" || last == first:
		return "by " + first
	}
	return "by " + first + ", edited by " + last
}
