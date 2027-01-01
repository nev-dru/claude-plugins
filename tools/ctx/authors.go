package main

import (
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"unicode"
)

// fileHistory is what git recorded for one file: the dates and author names of its first and latest commits.
// updated passes over a commit that only moved the file: tidying a hub's folders must not make old notes look new.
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
		h, seen := out[path]
		if !seen { // the log is newest first
			h.last = author
		}
		if h.updated == "" && f[0] != "R100" {
			h.updated = date
		}
		h.created, h.first = date, author
		out[path] = h
		if strings.HasPrefix(f[0], "R") && len(f) == 3 {
			now[unquoteGit(f[1])] = path
		}
	}
	return out
}

// uncommitted lists the files under root (path relative to root) whose text differs from the latest commit, staged
// or not. Files git does not track are not in it. Without --no-renames git would look for moves by content, and
// download old blobs for it.
func uncommitted(root string) map[string]bool {
	out := map[string]bool{}
	text, err := gitText(root, "--no-optional-locks", "diff", "HEAD", "--name-only", "-z", "--relative", "--no-renames", "--no-ext-diff", "--", ".")
	if err != nil {
		return out
	}
	for _, p := range strings.Split(text, "\x00") {
		out[p] = true
	}
	return out
}

// setUpdated dates each note that gives no date of its own for its last change: from its latest commit, and from
// the file when the text on disk was never committed. The file's date says nothing about a committed note: a clone
// or a pull gives the file the day it ran. In a shallow clone git names the oldest commit it has for every note
// unchanged since, so such a note can be older than it reads.
func setUpdated(notes []Note, root string, history map[string]fileHistory) {
	var edited map[string]bool
	if len(history) > 0 {
		edited = uncommitted(root)
	}
	for i := range notes {
		if notes[i].Updated != "" {
			continue
		}
		if rel, err := filepath.Rel(root, notes[i].Path); err == nil && !edited[filepath.ToSlash(rel)] {
			notes[i].Updated = history[filepath.ToSlash(rel)].updated
		}
		if notes[i].Updated == "" {
			notes[i].Updated = mtimeDate(notes[i].Path)
		}
	}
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
