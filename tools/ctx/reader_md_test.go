// ctx/reader_md_test.go
package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const sampleHubMD = `---
hub: payments
format: 1
audience: human
description: Card payments retry work
applies_to: [repo:payments-svc]
notes:
  decision: { folder: decisions, file: "{date}-{slug}.md", require: [title, date, status] }
  note:     { folder: notes, file: "{slug}.md", require: [title] }
  source:   { folder: "sources/{origin}", file: "{date}-{slug}.md", require: [title, date, origin_url] }
links: wikilink
stale_after: { research: 30d, default: 2y }
exclude: ["templates/**"]
---
# Payments
## Filing rules
- One decision per file.
`

func writeFile(t *testing.T, p, s string) {
	t.Helper()
	os.MkdirAll(filepath.Dir(p), 0o755)
	if err := os.WriteFile(p, []byte(s), 0o644); err != nil {
		t.Fatal(err)
	}
}

func TestParseHubSpec(t *testing.T) {
	s, err := parseHubSpec(sampleHubMD)
	if err != nil {
		t.Fatal(err)
	}
	if s.Audience != "human" || s.Description != "Card payments retry work" || s.AppliesTo[0] != "repo:payments-svc" || !strings.Contains(s.Rules, "One decision per file") {
		t.Fatalf("spec: %+v", s)
	}
	if s.kindFor("decisions/2026-10-07-retry.md") != "decision" || s.kindFor("sources/meetings/2026-10-01-x.md") != "source" || s.kindFor("README.md") != "" {
		t.Fatal("kind by folder")
	}
	if s.staleDays("research") != 30 || s.staleDays("decision") != 730 {
		t.Fatalf("stale: %d %d", s.staleDays("research"), s.staleDays("decision"))
	}
	var none *HubSpec
	if none.staleDays("research") != 90 || none.staleDays("note") != 365 {
		t.Fatal("built-in stale defaults")
	}
	if _, err := parseHubSpec("---\nhub: [unclosed\n---\n"); err == nil || !strings.Contains(err.Error(), "line") {
		t.Fatalf("a YAML error names the line: %v", err)
	}
	if _, err := parseHubSpec("# no frontmatter\n"); err == nil {
		t.Fatal("HUB.md needs frontmatter")
	}
}

func TestHubSpecBlockAndBelongs(t *testing.T) {
	s, err := parseHubSpec("---\nhub: orbit\nblock: ['(?i)project falcon']\n---\n# Orbit\n\n## What belongs here\n- Orbit decisions (ORB-*)\n- Not here: Go advice\n\n## Filing rules\n- One per file\n")
	if err != nil {
		t.Fatal(err)
	}
	if len(s.Block) != 1 || s.Block[0] != "(?i)project falcon" {
		t.Fatalf("block %v", s.Block)
	}
	if got := s.belongs(); got != "- Orbit decisions (ORB-*)\n- Not here: Go advice" {
		t.Fatalf("belongs %q", got)
	}
	var none *HubSpec
	if none.belongs() != "" {
		t.Fatal("nil spec")
	}
}

func TestVaultHubReadsKindsTitlesAndWikilinks(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "HUB.md"), sampleHubMD)
	writeFile(t, filepath.Join(root, "decisions", "2026-10-07-retry.md"), "---\ntitle: Retry policy\ndate: 2026-10-07\nstatus: active\n---\nWe retry twice. See [[vpn-setup|the VPN note]].\n")
	writeFile(t, filepath.Join(root, "notes", "vpn-setup.md"), "# VPN setup\n\nConnect with the lab profile first.\nThen run the check.\n\nSecond paragraph.\n")
	writeFile(t, filepath.Join(root, ".obsidian", "workspace.md"), "x")
	writeFile(t, filepath.Join(root, "templates", "decision.md"), "# Template\n")
	spec, _ := parseHubSpec(sampleHubMD)
	res := readMarkdownHub(Hub{Name: "payments", Path: root}, spec)
	if len(res.Notes) != 2 || len(res.Skipped) != 0 {
		t.Fatalf("notes %d skipped %v", len(res.Notes), res.Skipped)
	}
	byKey := map[string]Note{}
	for _, n := range res.Notes {
		byKey[n.Key()] = n
	}
	d, v := byKey["payments:decisions/2026-10-07-retry.md"], byKey["payments:notes/vpn-setup.md"]
	if d.Kind != "decision" || d.Title != "Retry policy" || d.Date != "2026-10-07" || d.StaleDays != 730 {
		t.Fatalf("decision %+v", d)
	}
	if v.Kind != "note" || v.Title != "VPN setup" || v.Summary != "Connect with the lab profile first. Then run the check." {
		t.Fatalf("note %+v", v)
	}
	if len(d.Links) != 1 || d.Links[0].Dst != "payments:notes/vpn-setup.md" || d.Links[0].Type != "related" {
		t.Fatalf("wikilink: %+v", d.Links)
	}
	if res.Extras.Description != "Card payments retry work" {
		t.Fatalf("extras %+v", res.Extras)
	}
}

func TestManagedIDFromFrontmatter(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "notes", "a.md"), "---\nid: 01MANAGED00000000000000000A\ntitle: A\n---\n")
	writeFile(t, filepath.Join(root, "notes", "b.md"), "---\nid: 01MANAGED00000000000000000A\ntitle: B\n---\n")
	spec, _ := parseHubSpec(sampleHubMD)
	res := readMarkdownHub(Hub{Name: "payments", Path: root}, spec)
	if len(res.Notes) != 1 || res.Notes[0].Key() != "payments/01MANAGED00000000000000000A" || len(res.Skipped) != 1 || !strings.Contains(res.Skipped[0], "duplicate id") {
		t.Fatalf("notes %+v skipped %v", res.Notes, res.Skipped)
	}
}

func TestPlainGlobHubSkipsBrokenFrontmatter(t *testing.T) {
	base := t.TempDir()
	writeFile(t, filepath.Join(base, "a", "memory", "x.md"), "---\ntitle: X\n---\nbody\n")
	writeFile(t, filepath.Join(base, "a", "memory", "bad.md"), "---\ntitle: [oops\n---\n")
	writeFile(t, filepath.Join(base, "b", "memory", "y.md"), "plain text only\n")
	res := readMarkdownHub(Hub{Name: "m", Path: base + "/*/memory"}, nil)
	keys := []string{}
	for _, n := range res.Notes {
		keys = append(keys, n.Key())
	}
	if strings.Join(keys, ",") != "m:a/memory/x.md,m:b/memory/y.md" || len(res.Skipped) != 1 {
		t.Fatalf("keys %v skipped %v", keys, res.Skipped)
	}
}

func TestFirstParagraphSkipsHeadingsAndCode(t *testing.T) {
	body := "# Title\n\n```\ncode\n```\n\n| a | b |\n\n- First line\n  continues\n\nNext.\n"
	if got := firstParagraph(body); got != "First line continues" {
		t.Fatalf("got %q", got)
	}
	if got := clip(strings.Repeat("a", 400), 300); len([]rune(got)) != 300 || !strings.HasSuffix(got, "…") {
		t.Fatalf("clip: %d", len([]rune(got)))
	}
}

func TestAgeLabels(t *testing.T) {
	now := time.Date(2026, 10, 13, 9, 0, 0, 0, time.Local)
	cases := map[string]string{"2026-10-10": "3d", "2026-09-22": "3w", "2026-05-02": "5mo", "2024-01-01": "2y"}
	for date, want := range cases {
		if got := ageLabel(ageDays(date, now)); got != want {
			t.Fatalf("%s: got %s want %s", date, got, want)
		}
	}
	if ageDays("not a date", now) != -1 {
		t.Fatal("bad dates have no age")
	}
}
