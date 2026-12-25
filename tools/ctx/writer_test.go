package main

import (
	"path/filepath"
	"strings"
	"testing"
	"time"
)

var writeNow = time.Date(2026, 10, 20, 9, 0, 0, 0, time.Local)

const testID = "01M4B9ABCDEFGHJKMNPQRSTVWX"

func teamTarget(t *testing.T) writeTarget {
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, "kinds.yaml"), "decision:   {label: decision,   review_days: 365, required: [sources]}\ngotcha: {label: gotcha, review_days: 180, required: [applies_to]}\n")
	wt, err := loadWriteTarget(Hub{Name: "team", Mode: "editable", Format: "builtin:ctx-agent", Visibility: "team"}, dir)
	if err != nil {
		t.Fatal(err)
	}
	return wt
}

func orbitTarget(t *testing.T) writeTarget {
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, "HUB.md"), "---\nhub: orbit\nlinks: wikilink\nnotes:\n  decision: { folder: decisions, file: \"{date}-{slug}.md\", require: [title, date, status] }\n  source: { folder: \"sources/{origin}\", file: \"{date}-{slug}.md\", require: [title, date, origin_url] }\nappend: { decision: timeline.md }\n---\n# Orbit\n")
	wt, err := loadWriteTarget(Hub{Name: "orbit", Mode: "editable", Format: "hub", Visibility: "team", Path: dir}, dir)
	if err != nil {
		t.Fatal(err)
	}
	return wt
}

func TestRenderTeamEntry(t *testing.T) {
	stamp := copyStamp("01M4C2ABCDEFGHJKMNPQRSTVWX", "Why.\n")
	n, err := teamTarget(t).render(PlanCopy{Hub: "team", Kind: "decision", Title: "Orbit sync retries 7 times", Body: "Why.",
		Fields: map[string]any{"summary": "Retry budget for sync pushes.", "owners": []any{"team:rumba"}, "sources": []any{"https://x/1"}}},
		testID, stamp, map[string]bool{}, writeNow)
	if err != nil {
		t.Fatal(err)
	}
	if n.Rel != filepath.Join("entries", testID+".md") {
		t.Fatalf("rel %s", n.Rel)
	}
	fm, body, ok := parseFrontmatter(n.Content)
	if !ok || fm["schema"] != "kb/v1" || fm["id"] != testID || fm["status"] != "active" || fm["copy"] != stamp || body != "Why.\n" {
		t.Fatalf("%v %q\n%s", fm, body, n.Content)
	}
	c := n.Content
	if !(strings.Index(c, "schema:") < strings.Index(c, "id:") && strings.Index(c, "id:") < strings.Index(c, "kind:") &&
		strings.Index(c, "summary:") < strings.Index(c, "status:") && strings.Index(c, "sources:") < strings.Index(c, "copy:")) {
		t.Fatalf("frontmatter order:\n%s", c)
	}
}

func TestRenderRefusesMissingFieldsAndUnknownKinds(t *testing.T) {
	tt := teamTarget(t)
	base := map[string]any{"summary": "s", "owners": []any{"team:x"}}
	for _, c := range []struct {
		copy PlanCopy
		want string
	}{
		{PlanCopy{Kind: "decision", Title: "T", Fields: base}, "sources"},
		{PlanCopy{Kind: "note", Title: "T", Fields: base}, "kinds: decision, gotcha"},
		{PlanCopy{Kind: "decision", Title: "T", Fields: map[string]any{"summary": "s", "owners": []any{"team:x"}, "sources": []any{"u"}, "foo": 1}}, `field "foo" is not allowed`},
		{PlanCopy{Kind: "decision", Title: "T", Fields: map[string]any{"summary": "s", "owners": []any{"team:x"}, "sources": []any{"u"}, "id": "X"}}, `field "id" is set by ctx`},
		{PlanCopy{Kind: "decision", Title: "  ", Fields: base}, "title is empty"},
	} {
		if _, err := tt.render(c.copy, testID, "", map[string]bool{}, writeNow); err == nil || !strings.Contains(err.Error(), c.want) {
			t.Errorf("%+v: got %v, want %q", c.copy, err, c.want)
		}
	}
}

func TestRenderHubFormatPatternAndAppend(t *testing.T) {
	ot := orbitTarget(t)
	taken := map[string]bool{}
	c := PlanCopy{Hub: "orbit", Kind: "decision", Title: "Retry budget is 7 attempts", Body: "Full jitter.", Fields: map[string]any{"status": "active"}}
	n, err := ot.render(c, testID, "", taken, writeNow)
	if err != nil {
		t.Fatal(err)
	}
	if n.Rel != filepath.Join("decisions", "2026-10-20-retry-budget-is-7-attempts.md") {
		t.Fatalf("rel %s", n.Rel)
	}
	if n.AppendRel != "timeline.md" || n.AppendLine != "- 2026-10-20 [[2026-10-20-retry-budget-is-7-attempts]] Retry budget is 7 attempts" {
		t.Fatalf("append %q %q", n.AppendRel, n.AppendLine)
	}
	fm, _, _ := parseFrontmatter(n.Content)
	if fm["id"] != testID || fm["title"] != "Retry budget is 7 attempts" || dateOf(fm["date"]) != "2026-10-20" || fm["status"] != "active" {
		t.Fatalf("%v", fm)
	}
	taken["orbit/"+n.Rel] = true
	n2, err := ot.render(c, "01M4B9ABCDEFGHJKMNPQRSTVWY", "", taken, writeNow)
	if err != nil || n2.Rel != filepath.Join("decisions", "2026-10-20-retry-budget-is-7-attempts-2.md") {
		t.Fatalf("a taken name gets -2: %s %v", n2.Rel, err)
	}
	if _, err := ot.render(PlanCopy{Kind: "source", Title: "Kickoff", Fields: map[string]any{"origin_url": "https://x"}}, testID, "", taken, writeNow); err == nil || !strings.Contains(err.Error(), "origin") {
		t.Fatalf("a {origin} folder needs fields.origin: %v", err)
	}
	s, err := ot.render(PlanCopy{Kind: "source", Title: "Kickoff", Fields: map[string]any{"origin_url": "https://x", "origin": "Meetings"}}, testID, "", taken, writeNow)
	if err != nil || s.Rel != filepath.Join("sources", "meetings", "2026-10-20-kickoff.md") {
		t.Fatalf("%s %v", s.Rel, err)
	}
}

func TestRenderPersonal(t *testing.T) {
	dir := t.TempDir()
	wt, err := loadWriteTarget(Hub{Name: "personal", Mode: "editable", Format: "builtin:ctx-personal", Path: dir}, "")
	if err != nil {
		t.Fatal(err)
	}
	n, err := wt.render(PlanCopy{Kind: "preference", Title: "Short answers", Body: "Lead with the answer.", Fields: map[string]any{"summary": "Answer first."}}, testID, "", map[string]bool{}, writeNow)
	if err != nil {
		t.Fatal(err)
	}
	fm, _, _ := parseFrontmatter(n.Content)
	if n.Rel != filepath.Join("entries", testID+".md") || fm["tier"] != "personal" || dateOf(fm["date"]) != "2026-10-20" || fm["kind"] != "preference" {
		t.Fatalf("%s %v", n.Rel, fm)
	}
	if _, err := wt.render(PlanCopy{Kind: "decision", Title: "X", Fields: map[string]any{"summary": "s"}}, testID, "", map[string]bool{}, writeNow); err == nil {
		t.Fatal("personal kinds are preference, fact, note")
	}
}

func TestSlugFallsBackToID(t *testing.T) {
	if s := slugify("🚀 !!!"); s != "" {
		t.Fatalf("slugify kept %q", s)
	}
	n, err := orbitTarget(t).render(PlanCopy{Kind: "decision", Title: "🚀 !!!", Fields: map[string]any{"status": "active"}}, testID, "", map[string]bool{}, writeNow)
	if err != nil || n.Rel != filepath.Join("decisions", "2026-10-20-"+strings.ToLower(testID)+".md") {
		t.Fatalf("%s %v", n.Rel, err)
	}
	if got := slugify("Ünïcode & Retry: budget—7"); got != "n-code-retry-budget-7" {
		t.Fatalf("slugify %q", got)
	}
}

func TestLoadWriteTargetRefusesUnwritableHubs(t *testing.T) {
	for _, h := range []Hub{
		{Name: "a", Mode: "read-only", Format: "hub"},
		{Name: "b", Mode: "editable", Format: "plain"},
		{Name: "c", Mode: "editable", Format: "local"},
		{Name: "d", Mode: "read-only", Format: "builtin:claude-memory"},
	} {
		if _, err := loadWriteTarget(h, t.TempDir()); err == nil || !strings.Contains(err.Error(), "cannot take writes") {
			t.Errorf("%s: %v", h.Name, err)
		}
	}
}
