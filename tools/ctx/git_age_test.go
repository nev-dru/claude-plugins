package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// These tests hold one ask: in a git hub of markdown notes, a note without a `modified` property gets its age from
// the hub's git history and not from its file's date, which is the day of the clone or pull that wrote it. So an
// old note is marked as old on its card, in ctx route and in the files ctx sync writes.

const tokenNote = "---\ntitle: The gateway token rotates every 30 days\nsummary: Rotate it before day 30.\napplies_to: [\"path:orbit-sync//src/sync/**\"]\n---\nAn expired token stops every upload.\n"
const tokenKey = "orbit:notes/token-rotation.md"

// gitAgeHub is a team hub, read on 2026-12-31, whose token note was last committed on 2025-03-02. A later commit
// touches another note, so the branch's latest date is not the token note's.
func gitAgeHub(t *testing.T) (url, work string) {
	t.Helper()
	old := cardNow
	cardNow = func() time.Time { return time.Date(2026, 12, 31, 9, 0, 0, 0, time.Local) }
	t.Cleanup(func() { cardNow = old })
	url, work = gitOrigin(t, map[string]string{"HUB.md": "---\nhub: orbit\nnotes:\n  note: { folder: notes }\n---\n# Orbit sync\n"})
	writeFile(t, filepath.Join(work, "notes", "token-rotation.md"), tokenNote)
	commitAs(t, work, "Dana Reyes", "2025-03-02", "token rotation")
	writeFile(t, filepath.Join(work, "notes", "chunk-size.md"), "---\ntitle: Upload chunks are 8 MB\n---\nThe gateway refuses more.\n")
	commitAs(t, work, "Dana Reyes", "2026-12-01", "chunk size")
	gitIn(t, work, "push", "-q", "origin", "main")
	return url, work
}

func wantCard(t *testing.T, db dbHandle, key, meta string) {
	t.Helper()
	if card := cardOf(t, db, key); !strings.Contains(card, "("+meta+")\n") {
		t.Errorf("want the card of %s to say (%s):\n%s", key, meta, card)
	}
}

func TestANotesAgeComesFromTheHubsGitHistory(t *testing.T) {
	url, _ := gitAgeHub(t)
	syncHome(t, &Hub{Name: "orbit", Git: url, Format: "hub", Visibility: "team"})
	db := syncNow(t) // a fresh clone: every file is dated today

	wantCard(t, db, tokenKey, "note · orbit · 22mo ⚠ · by Dana Reyes")
	wantCard(t, db, "orbit:notes/chunk-size.md", "note · orbit · 4w · by Dana Reyes")
	lines, err := route(db.DB, []string{"src/sync/upload.go"}, "")
	if want := "[" + tokenKey + "] The gateway token rotates every 30 days  (⚠ 22mo old · by Dana Reyes) → ctx get " + tokenKey; err != nil || strings.Join(lines, "\n") != want {
		t.Errorf("ctx route: %v\n%s\nwant:\n%s", err, strings.Join(lines, "\n"), want)
	}
	views, err := generateViews(db.DB, "orbit-sync")
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range []string{"docs/ctx/INDEX.md", ".claude/rules/ctx-orbit.md"} {
		if want := "[" + tokenKey + "] The gateway token rotates every 30 days  (⚠ old: last changed 2025-03-02)"; !strings.Contains(views[f], want) {
			t.Errorf("%s:\n%s\nwant a line with:\n%s", f, views[f], want)
		}
	}
}

// Moving a note changes none of its text, so an old note still reads as old after the hub's folders are tidied.
func TestAMovedNoteKeepsItsAge(t *testing.T) {
	url, work := gitAgeHub(t)
	os.MkdirAll(filepath.Join(work, "notes", "gateway"), 0o755)
	gitIn(t, work, "mv", "notes/token-rotation.md", "notes/gateway/token.md")
	commitAs(t, work, "Sam Okafor", "2026-12-20", "a folder for the gateway")
	gitIn(t, work, "push", "-q", "origin", "main")
	syncHome(t, &Hub{Name: "orbit", Git: url, Format: "hub"})
	wantCard(t, syncNow(t), "orbit:notes/gateway/token.md", "note · orbit · 22mo ⚠ · by Dana Reyes, edited by Sam Okafor")
}

func TestAModifiedPropertyComesBeforeGitHistory(t *testing.T) {
	url, work := gitAgeHub(t)
	writeFile(t, filepath.Join(work, "notes", "token-rotation.md"), strings.Replace(tokenNote, "summary:", "modified: 2026-12-26\nsummary:", 1))
	commitAs(t, work, "Dana Reyes", "2025-03-09", "say when it was last checked")
	gitIn(t, work, "push", "-q", "origin", "main")
	syncHome(t, &Hub{Name: "orbit", Git: url, Format: "hub"})
	wantCard(t, syncNow(t), tokenKey, "note · orbit · 5d · by Dana Reyes")
}

// Git has no date for text that was never committed, so there the file's date is the right one. A file whose date
// moved while its text stayed is not such a case.
func TestUncommittedTextIsDatedByItsFile(t *testing.T) {
	_, work := gitAgeHub(t)
	syncHome(t, &Hub{Name: "orbit", Path: work, Format: "hub", Mode: "editable"})
	saved := func(name, text string) {
		t.Helper()
		p, day := filepath.Join(work, "notes", name), time.Date(2026, 12, 28, 12, 0, 0, 0, time.Local)
		writeFile(t, p, text)
		if err := os.Chtimes(p, day, day); err != nil {
			t.Fatal(err)
		}
	}
	saved("token-rotation.md", tokenNote)
	saved("draft.md", "# Batch the small files\n")
	db := syncNow(t)
	wantCard(t, db, tokenKey, "note · orbit · 22mo ⚠ · by Dana Reyes")
	wantCard(t, db, "orbit:notes/draft.md", "note · orbit · 3d")

	saved("token-rotation.md", tokenNote+"The gateway mails a warning on day 25.\n")
	wantCard(t, syncNow(t), tokenKey, "note · orbit · 3d · by Dana Reyes")
}

// A shallow clone does not hold the commit that wrote an old note. The note then counts from the oldest commit
// there is, and gets its real age at the next sync after the missing commits are fetched.
func TestAShallowCloneDatesANoteByTheOldestCommitItHas(t *testing.T) {
	url, _ := gitAgeHub(t)
	clone := filepath.Join(t.TempDir(), "orbit")
	gitIn(t, filepath.Dir(clone), "clone", "-q", "--depth", "1", url, clone)
	syncHome(t, &Hub{Name: "orbit", Path: clone, Format: "hub"})
	wantCard(t, syncNow(t), tokenKey, "note · orbit · 4w · by Dana Reyes")

	gitIn(t, clone, "fetch", "-q", "--unshallow")
	wantCard(t, syncNow(t), tokenKey, "note · orbit · 22mo ⚠ · by Dana Reyes")
}

func TestAPersonalNotesAgeComesFromItsGitHistory(t *testing.T) {
	root := t.TempDir()
	gitIn(t, root, "init", "-q", "-b", "main")
	writeFile(t, filepath.Join(root, "entries", "token.md"), "---\nid: 01TOKEN000000000000000000A\ntitle: Token rotation\n---\nEvery 30 days.\n")
	commitAs(t, root, "Dana Reyes", "2025-03-02", "token")
	res := readHub(Hub{Name: "personal", Path: root, Format: "builtin:ctx-personal"})
	if len(res.Notes) != 1 || res.Notes[0].Updated != "2025-03-02" {
		t.Fatalf("%+v", res.Notes)
	}
}
