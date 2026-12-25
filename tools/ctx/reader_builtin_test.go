// ctx/reader_builtin_test.go
package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func gitAt(t *testing.T, dir, date string, args ...string) {
	t.Helper()
	cmd := exec.Command("git", append([]string{"-C", dir}, args...)...)
	cmd.Env = append(os.Environ(), "GIT_AUTHOR_NAME=t", "GIT_AUTHOR_EMAIL=t@t", "GIT_COMMITTER_NAME=t", "GIT_COMMITTER_EMAIL=t@t",
		"GIT_AUTHOR_DATE="+date+"T12:00:00", "GIT_COMMITTER_DATE="+date+"T12:00:00")
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("git %v: %v %s", args, err, out)
	}
}

const idA, idB, idC = "01J9ZK3Q7R8M2V5X1B4N6D8F1A", "01J9ZK3Q7R8M2V5X1B4N6D8F1B", "01J9ZK3Q7R8M2V5X1B4N6D8F1C"

func TestAgentHubReadsEntriesWithGitDates(t *testing.T) {
	root := t.TempDir()
	gitAt(t, root, "2026-09-01", "init", "-q", "-b", "main")
	writeFile(t, filepath.Join(root, "kinds.yaml"), "decision: {review_days: 365}\ngotcha: {review_days: 180}\n")
	writeFile(t, filepath.Join(root, "sources.yaml"), "kb: {description: Reviewed team knowledge, kind: index}\n")
	writeFile(t, filepath.Join(root, "howto", "jira.md"), "JQL: project = X\n")
	writeFile(t, filepath.Join(root, "entries", idA+".md"), "---\nid: "+idA+"\nkind: decision\ntitle: Old rule\nsummary: The old rule.\nstatus: deprecated\napplies_to: [\"component:pay\"]\nlabels: {domain: [payments]}\n---\n## Why\nold\n")
	gitAt(t, root, "2026-09-01", "add", ".")
	gitAt(t, root, "2026-09-01", "commit", "-q", "-m", "a")
	writeFile(t, filepath.Join(root, "entries", idB+".md"), "---\nid: "+idB+"\nkind: gotcha\ntitle: New rule\nsummary: The new rule.\nstatus: active\nsupersedes: ["+idA+"]\napplies_to: [\"repo:rumbaw\"]\n---\n## Do\nnew\n")
	gitAt(t, root, "2026-09-10", "add", ".")
	gitAt(t, root, "2026-09-10", "commit", "-q", "-m", "b")
	writeFile(t, filepath.Join(root, "entries", idC+".md"), "---\nid: "+idC+"\nkind: decision\ntitle: Draft\nsummary: s\n---\n")
	res := readAgentHub(Hub{Name: "team", Path: root, Format: "builtin:ctx-agent"})
	if len(res.Notes) != 3 {
		t.Fatalf("notes %d skipped %v", len(res.Notes), res.Skipped)
	}
	n := map[string]Note{}
	for _, x := range res.Notes {
		n[x.ID] = x
	}
	a, b, c := n[idA], n[idB], n[idC]
	if a.Updated != "2026-09-01" || a.ReviewBy != "2027-09-01" || a.Scope != "pay" || a.SupersededBy != "team/"+idB || a.Date != "2026-09-01" {
		t.Fatalf("A %+v", a)
	}
	if b.Updated != "2026-09-10" || b.ReviewBy != "2027-03-09" || b.Scope != "rumbaw" || b.Key() != "team/"+idB {
		t.Fatalf("B %+v", b)
	}
	if c.Updated != time.Now().Format("2006-01-02") {
		t.Fatalf("uncommitted entries are dated today: %+v", c)
	}
	if res.Extras.SourcesYAML == "" || res.Extras.Howtos["jira"] != "JQL: project = X\n" {
		t.Fatalf("extras %+v", res.Extras)
	}
	foundSupersedes := false
	for _, l := range b.Links {
		foundSupersedes = foundSupersedes || (l.Type == "supersedes" && l.Dst == "team/"+idA)
	}
	if !foundSupersedes {
		t.Fatalf("links %+v", b.Links)
	}
}

func TestPersonalHubReadsEntriesAndProjects(t *testing.T) {
	home, _ := personalHome(t)
	local := filepath.Join(home, ".config", "ctx", "local")
	writeFile(t, filepath.Join(local, "entries", "01PERSONAL0000000000000000A.md"), "---\nid: 01PERSONAL0000000000000000A\nkind: preference\ntitle: 'Weekends are for trail running'\nsummary: 'No meetings on Saturday mornings.'\ndate: 2026-10-05\n---\n")
	writeFile(t, filepath.Join(local, "projects", "P-code-alpha-abc123.md"), "---\nid: P-code-alpha-abc123\nkind: project\ntitle: 'alpha'\nsummary: 'Alpha.'\npath: "+filepath.Join(home, "code", "alpha")+"\n---\n")
	writeFile(t, filepath.Join(local, "vex.db"), "not markdown")
	res := readPersonalHub(Hub{Name: "personal", Path: "~/.config/ctx/local"})
	if len(res.Notes) != 2 {
		t.Fatalf("notes %+v", res.Notes)
	}
	e, p := res.Notes[0], res.Notes[1]
	if e.Key() != "personal/01PERSONAL0000000000000000A" || e.Kind != "preference" || e.Date != "2026-10-05" || e.Scope != "personal" {
		t.Fatalf("entry %+v", e)
	}
	if p.Kind != "project" || p.Scope != "~/code/alpha" || p.StaleDays != 0 {
		t.Fatalf("project %+v", p)
	}
}

func TestMemoryHubMapsTypeDescriptionModified(t *testing.T) {
	base := t.TempDir()
	mem := filepath.Join(base, "-Users-x-dev-rumbaw", "memory")
	writeFile(t, filepath.Join(mem, "MEMORY.md"), "- [a](a.md)\n")
	writeFile(t, filepath.Join(mem, "release-checklist.md"), "---\nname: release-checklist\ndescription: \"run the smoke test before tagging a release\"\nmetadata:\n  node_type: memory\n  type: reference\n  modified: 2026-09-02T10:00:00.000Z\n---\nbody\n")
	writeFile(t, filepath.Join(mem, "old.md"), "---\nname: old-style\ntype: feedback\n---\nFirst line of the body.\n")
	res := readMemoryHub(Hub{Name: "claude-memory", Path: base + "/*/memory"})
	if len(res.Notes) != 2 {
		t.Fatalf("MEMORY.md must be skipped: %+v", res.Notes)
	}
	n := map[string]Note{}
	for _, x := range res.Notes {
		n[x.ID] = x
	}
	v := n["-Users-x-dev-rumbaw/memory/release-checklist.md"]
	if v.Key() != "claude-memory:-Users-x-dev-rumbaw/memory/release-checklist.md" || v.Kind != "reference" || v.Title != "release checklist" ||
		v.Summary != "run the smoke test before tagging a release" || v.Updated != "2026-09-02" || v.Display != "rumbaw memory" {
		t.Fatalf("memory note %+v", v)
	}
	if o := n["-Users-x-dev-rumbaw/memory/old.md"]; o.Kind != "feedback" || o.Summary != "First line of the body." {
		t.Fatalf("old-style memory %+v", o)
	}
}

func TestRepoDocsDatesAndSuperseded(t *testing.T) {
	_, root := personalHome(t)
	makeRepo(t, filepath.Join(root, "proj"), "", "# P\n\nA project.\n")
	saveConfig(config{CodeRoots: []string{root}})
	dir := filepath.Join(root, "proj", "docs", "research")
	writeFile(t, filepath.Join(dir, "2025-01-10-vector-dbs.md"), "# Vector databases for local search\nNotes.\n")
	writeFile(t, filepath.Join(dir, "2026-10-01-old.md"), "---\ntitle: Old view\ndate: 2026-10-01\nquestion: Which store?\nstatus: superseded\n---\n")
	writeFile(t, filepath.Join(root, "proj", "docs", "specs", "design.md"), "---\ntitle: Design\ndate: 2026-10-03\n---\n# Design\n")
	res := readRepoDocsHub(Hub{Name: "repo-docs", Format: "builtin:repo-docs"})
	n := map[string]Note{}
	for _, x := range res.Notes {
		n[x.ID] = x
	}
	v := n["proj/docs/research/2025-01-10-vector-dbs.md"]
	if v.Kind != "research" || v.Date != "2025-01-10" || v.Updated != "2025-01-10" || v.Title != "Vector databases for local search" || v.StaleDays != 90 || v.Scope != "proj" {
		t.Fatalf("research %+v", v)
	}
	o := n["proj/docs/research/2026-10-01-old.md"]
	if o.Status != "superseded" || !strings.Contains(o.Summary, "Which store?") || !strings.Contains(o.Summary, "superseded") {
		t.Fatalf("superseded %+v", o)
	}
	if s := n["proj/docs/specs/design.md"]; s.Kind != "spec" || s.Date != "2026-10-03" {
		t.Fatalf("spec %+v", s)
	}
	roots := readRoots(Hub{Name: "repo-docs", Format: "builtin:repo-docs"})
	if len(roots) != 2 || !strings.HasSuffix(roots[0], "docs/research") || !strings.HasSuffix(roots[1], "docs/specs") {
		t.Fatalf("roots %v", roots)
	}
}

func TestReadHubFallsBackToPlainOnBadSpec(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "HUB.md"), "---\nhub: [broken\n---\n")
	writeFile(t, filepath.Join(root, "a.md"), "# A\nText.\n")
	res := readHub(Hub{Name: "x", Path: root, Format: "hub"})
	if res.Warning == "" || len(res.Notes) != 1 || res.Notes[0].Title != "A" {
		t.Fatalf("fallback: %+v", res)
	}
}

// A copied personal note (same id twice) is skipped and reported, never a failed sync.
func TestPersonalDuplicateIDIsSkipped(t *testing.T) {
	home, _ := personalHome(t)
	local := filepath.Join(home, ".config", "ctx", "local")
	writeFile(t, filepath.Join(local, "entries", "a.md"), "---\nid: 01ABC\ntitle: A\n---\n")
	writeFile(t, filepath.Join(local, "entries", "b.md"), "---\nid: 01ABC\ntitle: B copy\n---\n")
	res := readPersonalHub(Hub{Name: "personal", Path: "~/.config/ctx/local"})
	if len(res.Notes) != 1 || len(res.Skipped) != 1 || !strings.Contains(res.Skipped[0], "duplicate id") {
		t.Fatalf("notes %+v skipped %v", res.Notes, res.Skipped)
	}
}
