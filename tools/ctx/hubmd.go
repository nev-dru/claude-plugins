// ctx/hubmd.go
package main

import (
	"fmt"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"

	"gopkg.in/yaml.v3"
)

// NotePattern is where one kind of note lives in a hub and what it must have (writes enforce it in part 2).
type NotePattern struct {
	Folder  string   `yaml:"folder"`
	File    string   `yaml:"file"`
	Require []string `yaml:"require"`
}

// HubSpec is a hub's HUB.md: frontmatter with the patterns ctx follows, and a body of filing rules (spec §4.2).
type HubSpec struct {
	Hub         string                 `yaml:"hub"`
	Format      int                    `yaml:"format"`
	Audience    string                 `yaml:"audience"`
	Description string                 `yaml:"description"`
	AppliesTo   []string               `yaml:"applies_to"`
	Notes       map[string]NotePattern `yaml:"notes"`
	Links       string                 `yaml:"links"`
	Append      map[string]string      `yaml:"append"`
	StaleAfter  map[string]string      `yaml:"stale_after"`
	Exclude     []string               `yaml:"exclude"`
	Owners      []string               `yaml:"owners"`
	Block       []string               `yaml:"block"` // terms that must not leave this hub (hub routing spec §4.3)
	// Publish is how a confirmed note reaches the hub's branch: push (the default), or request, where the
	// writer's commit goes to a branch of their own and waits in a merge or pull request.
	Publish string `yaml:"publish"`
	Rules   string `yaml:"-"`
}

func parseHubSpec(text string) (*HubSpec, error) {
	if !strings.HasPrefix(text, "---\n") {
		return nil, fmt.Errorf("HUB.md has no frontmatter")
	}
	end := strings.Index(text[4:], "\n---")
	if end < 0 {
		return nil, fmt.Errorf("HUB.md frontmatter is not closed")
	}
	var s HubSpec
	if err := yaml.Unmarshal([]byte(text[4:4+end]), &s); err != nil {
		return nil, fmt.Errorf("HUB.md frontmatter: %w", err)
	}
	if s.Audience == "" {
		s.Audience = "human"
	}
	if s.Audience != "human" && s.Audience != "llm" {
		return nil, fmt.Errorf("HUB.md audience must be human or llm, got %q", s.Audience)
	}
	if s.Links == "" {
		s.Links = "wikilink"
	}
	var err error
	if s.Publish, err = publishIn(text); err != nil {
		return nil, err
	}
	for k, v := range s.StaleAfter {
		if _, err := parseDays(v); err != nil {
			return nil, fmt.Errorf("HUB.md stale_after.%s: %w", k, err)
		}
	}
	s.Rules = strings.TrimPrefix(text[4+end+4:], "\n")
	return &s, nil
}

var publishLineRe = regexp.MustCompile(`(?m)^\s*["']?publish["']?\s*:.*$`)

// publishIn reads publish from the text of a HUB.md by itself: push when it says nothing, and an error when it says
// anything but push or request. A mistake elsewhere in the file must not turn a hub that asks for requests into one
// that takes pushes, so when the frontmatter cannot be read as a whole, the publish line alone is.
func publishIn(text string) (string, error) {
	var s struct {
		Publish string `yaml:"publish"`
	}
	front, whole := text, false
	if rest, ok := strings.CutPrefix(text, "---\n"); ok {
		if end := strings.Index(rest, "\n---"); end >= 0 {
			front = rest[:end]
			whole = yaml.Unmarshal([]byte(front), &s) == nil
		}
	}
	if !whole {
		lines := publishLineRe.FindAllString(front, -1)
		for i := range lines {
			lines[i] = strings.TrimSpace(lines[i])
		}
		s.Publish = ""
		if err := yaml.Unmarshal([]byte(strings.Join(lines, "\n")), &s); err != nil {
			return "", fmt.Errorf("HUB.md publish: %w", err)
		}
	}
	switch s.Publish {
	case "":
		return "push", nil
	case "push", "request":
		return s.Publish, nil
	}
	return "", fmt.Errorf("HUB.md publish must be push or request, got %q", s.Publish)
}

var daysRe = regexp.MustCompile(`^(\d+)(d|w|mo|y)$`)

// parseDays reads 90d, 6w, 3mo or 2y as a number of days.
func parseDays(v string) (int, error) {
	m := daysRe.FindStringSubmatch(strings.TrimSpace(v))
	if m == nil {
		return 0, fmt.Errorf("%q is not a duration like 90d, 6w, 3mo or 2y", v)
	}
	n, _ := strconv.Atoi(m[1])
	return n * map[string]int{"d": 1, "w": 7, "mo": 30, "y": 365}[m[2]], nil
}

// defaultStaleDays: research older than 90 days is flagged (tools, APIs and prices change); anything else after a year.
func defaultStaleDays(kind string) int {
	if kind == "research" {
		return researchStaleDays
	}
	return 365
}

// staleDays is the ⚠ threshold for a kind: stale_after[kind], else stale_after[default], else the built-in default.
func (s *HubSpec) staleDays(kind string) int {
	if s != nil {
		for _, k := range []string{kind, "default"} {
			if v, ok := s.StaleAfter[k]; ok {
				d, _ := parseDays(v)
				return d
			}
		}
	}
	return defaultStaleDays(kind)
}

// kindFor assigns a kind by folder: the longest pattern folder that prefixes rel. A placeholder such as
// {origin} ends the prefix.
func (s *HubSpec) kindFor(rel string) string {
	if s == nil {
		return ""
	}
	best, bestLen := "", 0
	for kind, p := range s.Notes {
		f := p.Folder
		if i := strings.Index(f, "{"); i >= 0 {
			f = f[:i]
		}
		f = strings.Trim(f, "/")
		if f != "" && strings.HasPrefix(rel, f+"/") && len(f) > bestLen {
			best, bestLen = kind, len(f)
		}
	}
	return best
}

// hubSpecPath is where a hub's HUB.md is read from: the hub root, or ctx's local copy for an accepted
// (format local) or pending (format draft) draft.
func hubSpecPath(h Hub) string {
	switch h.Format {
	case "local":
		return filepath.Join(hubsDir(), h.Name+".HUB.md")
	case "draft":
		return filepath.Join(hubsDir(), h.Name+".draft.HUB.md")
	}
	return filepath.Join(h.Root(), "HUB.md")
}

// belongs is the body's "## What belongs here" section without its heading (hub routing spec §4.2), for the
// model choosing a hub; "" when the HUB.md has none.
func (s *HubSpec) belongs() string {
	if s == nil {
		return ""
	}
	for _, sec := range splitSections(s.Rules) {
		if strings.EqualFold(strings.TrimSpace(sec.heading), "What belongs here") {
			return strings.TrimSpace(sec.text)
		}
	}
	return ""
}
