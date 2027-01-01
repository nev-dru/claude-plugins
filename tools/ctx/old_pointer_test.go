package main

import (
	"strings"
	"testing"
	"time"
)

// These tests hold one ask: wherever ctx puts a pointer into a session unasked, a note past its age limit says
// so. The places are ctx route, whose lines the mod adds to a prompt, and the two files ctx sync writes into a
// repository. A note within its limit must read as it did, so that pointers stay short.

const oldPointerHubMD = "---\nhub: orbit\nnotes:\n  note: { folder: notes }\n  runbook: { folder: runbooks }\nstale_after: { runbook: 90d }\n---\n# Orbit sync\n"

func oldPointerNote(title, summary, modified string) string {
	return "---\ntitle: " + title + "\nsummary: " + summary + "\nmodified: " + modified + "\napplies_to: [\"path:orbit-sync//src/upload/**\"]\n---\nDetails.\n"
}

// oldPointerHub syncs a team hub read on 2026-12-31 that holds three notes about src/upload/**:
//   - upload-retries, last changed 2025-03-02: 669 days, past the 365 days a note gets by default
//   - gateway-restart, last changed 2026-09-01: 121 days, past the 90 days this hub gives a runbook
//   - chunk-size, last changed 2026-12-01: 30 days, within its limit
func oldPointerHub(t *testing.T) dbHandle {
	t.Helper()
	old := cardNow
	cardNow = func() time.Time { return time.Date(2026, 12, 31, 9, 0, 0, 0, time.Local) }
	t.Cleanup(func() { cardNow = old })
	url, work := gitOrigin(t, map[string]string{"HUB.md": oldPointerHubMD})
	writeFile(t, work+"/notes/upload-retries.md", oldPointerNote("Upload retries stop after 7 attempts", "The client gives up after the seventh attempt and parks the file.", "2025-03-02"))
	writeFile(t, work+"/runbooks/gateway-restart.md", oldPointerNote("Restart the upload gateway", "Drain the queue first, then restart.", "2026-09-01"))
	writeFile(t, work+"/notes/chunk-size.md", oldPointerNote("Upload chunks are 8 MB", "The gateway refuses a chunk above 8 MB.", "2026-12-01"))
	commitAs(t, work, "Dana Reyes", "2026-12-01", "upload notes")
	gitIn(t, work, "push", "-q", "origin", "main")
	syncHome(t, &Hub{Name: "orbit", Git: url, Format: "hub", Visibility: "team"})
	return syncNow(t)
}

func TestRoutePointerSaysWhenItsNoteIsPastItsAgeLimit(t *testing.T) {
	db := oldPointerHub(t)
	lines, err := route(db.DB, []string{"src/upload/client.go"}, "")
	if err != nil {
		t.Fatal(err)
	}
	want := []string{
		"[orbit:runbooks/gateway-restart.md] Restart the upload gateway  (⚠ 4mo old · by Dana Reyes) → ctx get orbit:runbooks/gateway-restart.md",
		"[orbit:notes/chunk-size.md] Upload chunks are 8 MB  (by Dana Reyes) → ctx get orbit:notes/chunk-size.md",
		"[orbit:notes/upload-retries.md] Upload retries stop after 7 attempts  (⚠ 22mo old · by Dana Reyes) → ctx get orbit:notes/upload-retries.md",
	}
	if strings.Join(lines, "\n") != strings.Join(want, "\n") {
		t.Fatalf("the pointers the mod adds to a prompt:\n%s\nwant:\n%s", strings.Join(lines, "\n"), strings.Join(want, "\n"))
	}
}

func TestGeneratedFilesSayWhenANoteIsPastItsAgeLimit(t *testing.T) {
	db := oldPointerHub(t)
	views, err := generateViews(db.DB, "orbit-sync")
	if err != nil {
		t.Fatal(err)
	}
	wantIndex := "# Team knowledge index (orbit-sync)\n\nFetch an entry: `ctx get <ID>`. Search: `ctx search \"<question>\"`.\n\n## orbit\n" +
		"- [orbit:runbooks/gateway-restart.md] Restart the upload gateway  (⚠ old: last changed 2026-09-01) — Drain the queue first, then restart.\n" +
		"- [orbit:notes/chunk-size.md] Upload chunks are 8 MB — The gateway refuses a chunk above 8 MB.\n" +
		"- [orbit:notes/upload-retries.md] Upload retries stop after 7 attempts  (⚠ old: last changed 2025-03-02) — The client gives up after the seventh attempt and parks the file.\n\n"
	if got := views["docs/ctx/INDEX.md"]; got != wantIndex {
		t.Errorf("docs/ctx/INDEX.md:\n%s\nwant:\n%s", got, wantIndex)
	}
	wantRule := "---\npaths:\n  - \"src/upload/**\"\n---\n" +
		"- [orbit:runbooks/gateway-restart.md] Restart the upload gateway  (⚠ old: last changed 2026-09-01) → ctx get orbit:runbooks/gateway-restart.md\n" +
		"- [orbit:notes/chunk-size.md] Upload chunks are 8 MB → ctx get orbit:notes/chunk-size.md\n" +
		"- [orbit:notes/upload-retries.md] Upload retries stop after 7 attempts  (⚠ old: last changed 2025-03-02) → ctx get orbit:notes/upload-retries.md\n"
	if got := views[".claude/rules/ctx-orbit.md"]; got != wantRule {
		t.Errorf(".claude/rules/ctx-orbit.md:\n%s\nwant:\n%s", got, wantRule)
	}
}
