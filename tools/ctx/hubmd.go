// ctx/hubmd.go
package main

import (
	"bytes"
	"context"
	"fmt"
	"os"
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

// publishIn reads publish from the text of a HUB.md by itself: push when no line names it, and an error when it says
// anything but push or request, nothing at all included. A mistake elsewhere in the file must not turn a hub that
// asks for requests into one that takes pushes, so when the frontmatter cannot be read as a whole, the publish line
// alone is, and a value that is not on that line cannot be read.
func publishIn(text string) (string, error) {
	var s struct {
		Publish yaml.Node `yaml:"publish"` // a node tells publish with no value from no publish at all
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
		s.Publish = yaml.Node{}
		if err := yaml.Unmarshal([]byte(strings.Join(lines, "\n")), &s); err != nil {
			return "", fmt.Errorf("HUB.md publish: %w", err)
		}
	}
	switch said := s.Publish; {
	case said.IsZero():
		return "push", nil
	case said.Kind != yaml.ScalarNode || said.Value == "":
		return "", fmt.Errorf("HUB.md publish must be push or request on the same line, as in publish: request")
	case said.Value != "push" && said.Value != "request":
		return "", fmt.Errorf("HUB.md publish must be push or request, got %q", said.Value)
	default:
		return said.Value, nil
	}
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

// acceptedSpecPath is the draft HUB.md the person accepted for a hub. It stays after the hub has its own HUB.md while
// it holds a block term that file does not (adoptOwnSpec).
func acceptedSpecPath(name string) string { return filepath.Join(hubsDir(), name+".HUB.md") }

// ownSpecPath is the HUB.md in the hub's folder, or "" when there is none.
func ownSpecPath(h Hub) string {
	if root := h.Root(); root != "" && fileExists(filepath.Join(root, "HUB.md")) {
		return filepath.Join(root, "HUB.md")
	}
	return ""
}

// hubSpecPath is where a hub's HUB.md is read from: the hub root, or ctx's local copy for an accepted
// (format local) or pending (format draft) draft.
func hubSpecPath(h Hub) string {
	switch h.Format {
	case "local":
		return acceptedSpecPath(h.Name)
	case "draft":
		return filepath.Join(hubsDir(), h.Name+".draft.HUB.md")
	}
	return filepath.Join(h.Root(), "HUB.md")
}

// syncedSpecPath is ctx's copy of the HUB.md that was in the hub's folder at the last sync, empty when there was none.
// The notes of that sync stay searchable while the folder is away, and the copy says what must not leave the hub.
func syncedSpecPath(name string) string { return filepath.Join(hubsDir(), name+".synced.HUB.md") }

// keepSyncedSpec brings the copy up to date. While the folder is away, or its HUB.md cannot be opened, the last copy
// stays.
func keepSyncedSpec(h Hub) error {
	root := h.Root()
	if root == "" {
		return nil
	}
	b, err := os.ReadFile(filepath.Join(root, "HUB.md"))
	// The folder is looked at after the read: a drive that goes away in between is not a hub without a HUB.md.
	if err != nil && !(os.IsNotExist(err) && dirExists(root)) {
		return nil
	}
	return keepSpec(syncedSpecPath(h.Name), b)
}

// blockListFiles are the files at a hub's root that can list terms to block: a sync keeps the branch's copy of each.
var blockListFiles = []string{"HUB.md", "block.yaml"}

// fetchedPath is ctx's copy of the file that a git hub's branch held at the last sync that fetched it, empty when it
// held none. The hub's folder may be on another branch, or hold changes that keep a sync from updating it.
func fetchedPath(name, file string) string { return filepath.Join(hubsDir(), name+".fetched."+file) }

// branchFile is the file that h's branch holds in its repository as last fetched, empty when it holds none. An error
// can mean that the host stopped answering: ctx clones without file contents, and git downloads one when it is read.
func branchFile(h Hub, file string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), gitTimeout)
	defer cancel()
	cmd := gitProcess(ctx, h.Root(), "cat-file", "--batch", "--follow-symlinks")
	cmd.Stdin = strings.NewReader("origin/" + h.Branch + ":" + file + "\n")
	out, err := cmd.Output()
	if err != nil {
		return nil, fmt.Errorf("git cat-file: %w", err)
	}
	// "<id> blob <size>", then the file and one more line break. Any other first line says that there is no such file.
	head, text, _ := bytes.Cut(out, []byte("\n"))
	if f := strings.Fields(string(head)); len(f) != 3 || f[1] != "blob" {
		return nil, nil
	}
	return text, nil
}

func keepSpec(p string, b []byte) error {
	if old, err := os.ReadFile(p); err == nil && bytes.Equal(old, b) {
		return nil
	}
	if err := os.MkdirAll(hubsDir(), 0o755); err != nil {
		return err
	}
	if err := os.WriteFile(p+".tmp", b, 0o644); err != nil {
		return err
	}
	return os.Rename(p+".tmp", p)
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
