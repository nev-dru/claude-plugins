// ctx/reader_md.go
package main

import (
	"crypto/sha256"
	"encoding/hex"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"

	"github.com/bmatcuk/doublestar/v4"
	"gopkg.in/yaml.v3"
)

// hubExtras is what a hub carries besides notes: the team hub's declared sources and howtos, and a
// HUB.md's description and coverage.
type hubExtras struct {
	SourcesYAML string            `json:"sources_yaml,omitempty"`
	Howtos      map[string]string `json:"howtos,omitempty"`
	Description string            `json:"description,omitempty"`
	AppliesTo   []string          `json:"applies_to,omitempty"`
}

// readResult is one hub as its reader saw it.
type readResult struct {
	Notes   []Note    `json:"notes"`
	Extras  hubExtras `json:"extras"`
	Skipped []string  `json:"skipped,omitempty"` // files that failed to parse, or duplicate ids
	Warning string    `json:"warning,omitempty"` // e.g. a HUB.md that failed to parse
}

// markdownFiles lists .md files under root, sorted, skipping dot-folders, node_modules, symlinks and paths
// matching an exclude glob (relative to root).
func markdownFiles(root string, exclude []string) []string {
	var out []string
	filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if err != nil || d.Type()&fs.ModeSymlink != 0 {
			return nil
		}
		if d.IsDir() {
			if p != root && (strings.HasPrefix(d.Name(), ".") || d.Name() == "node_modules") {
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(d.Name(), ".md") {
			return nil
		}
		rel, _ := filepath.Rel(root, p)
		for _, g := range exclude {
			if ok, _ := doublestar.Match(g, filepath.ToSlash(rel)); ok {
				return nil
			}
		}
		out = append(out, p)
		return nil
	})
	sort.Strings(out)
	return out
}

// parseFrontmatter splits YAML frontmatter from the body. ok is false only when frontmatter is present
// and not valid YAML; a file without frontmatter is all body.
func parseFrontmatter(s string) (map[string]any, string, bool) {
	fm := map[string]any{}
	if !strings.HasPrefix(s, "---\n") {
		return fm, s, true
	}
	end := strings.Index(s[4:], "\n---")
	if end < 0 {
		return fm, s, true
	}
	if err := yaml.Unmarshal([]byte(s[4:4+end]), &fm); err != nil {
		return nil, "", false
	}
	if fm == nil {
		fm = map[string]any{}
	}
	return fm, strings.TrimPrefix(s[4+end+4:], "\n"), true
}

var wikiRe = regexp.MustCompile(`\[\[([^\]|#\n]+)(?:[#|][^\]\n]*)?\]\]`)

func titleOf(fm map[string]any, body, path string) string {
	for _, k := range []string{"title", "name"} {
		if s := strings.TrimSpace(str(fm[k])); s != "" {
			return s
		}
	}
	for _, l := range strings.Split(body, "\n") {
		if strings.HasPrefix(l, "# ") {
			return strings.TrimSpace(l[2:])
		}
	}
	return strings.TrimSuffix(filepath.Base(path), ".md")
}

// firstParagraph is the first prose paragraph (headings, code, tables and rules skipped), at most 300 characters.
func firstParagraph(body string) string {
	var para []string
	inCode := false
	for _, l := range strings.Split(body, "\n") {
		t := strings.TrimSpace(l)
		if strings.HasPrefix(t, "```") {
			inCode = !inCode
			continue
		}
		if inCode {
			continue
		}
		if t == "" || strings.HasPrefix(t, "#") || strings.HasPrefix(t, "|") || strings.HasPrefix(t, "---") {
			if len(para) > 0 {
				break
			}
			continue
		}
		para = append(para, strings.TrimSpace(strings.TrimLeft(t, "-*> ")))
	}
	return clip(strings.Join(para, " "), 300)
}

func clip(s string, n int) string {
	r := []rune(s)
	if len(r) <= n {
		return s
	}
	return strings.TrimSpace(string(r[:n-1])) + "…"
}

func summaryOf(fm map[string]any, body string) string {
	for _, k := range []string{"summary", "description"} {
		if s := strings.TrimSpace(str(fm[k])); s != "" {
			return clip(s, 300)
		}
	}
	return firstParagraph(body)
}

func hashBody(body string) string {
	sum := sha256.Sum256([]byte(body))
	return hex.EncodeToString(sum[:])
}

func labelsOf(v any) map[string][]string {
	out := map[string][]string{}
	m, _ := v.(map[string]any)
	for k, vv := range m {
		out[k] = stringList(vv)
	}
	return out
}

var knownStatus = map[string]bool{"active": true, "disputed": true, "deprecated": true, "draft": true, "superseded": true}

func statusOf(fm map[string]any) string {
	if s := str(fm["status"]); knownStatus[s] {
		return s
	}
	return "active"
}

func mtimeDate(p string) string {
	st, err := os.Stat(p)
	if err != nil {
		return ""
	}
	return st.ModTime().Format("2006-01-02")
}

// readMarkdownHub reads a plain hub (spec nil) or one described by a HUB.md. Notes are adopted (key
// hub:path) unless the HUB.md hub gives them an id property.
func readMarkdownHub(h Hub, spec *HubSpec) readResult {
	var res readResult
	base := h.Root()
	exclude := append([]string{}, h.Exclude...)
	if spec != nil {
		exclude = append(exclude, spec.Exclude...)
		res.Extras.Description, res.Extras.AppliesTo = spec.Description, spec.AppliesTo
	}
	seen := map[string]bool{}
	byName := map[string]string{} // lower-case file name without .md → key, for [[wikilinks]]
	for _, root := range h.Roots() {
		for _, p := range markdownFiles(root, exclude) {
			if p == filepath.Join(base, "HUB.md") {
				continue // the contract is not a note
			}
			b, err := os.ReadFile(p)
			if err != nil {
				res.Skipped = append(res.Skipped, p)
				continue
			}
			fm, body, ok := parseFrontmatter(string(b))
			if !ok {
				res.Skipped = append(res.Skipped, p)
				continue
			}
			rel, _ := filepath.Rel(base, p)
			n := Note{Hub: h.Name, ID: filepath.ToSlash(rel), Adopted: true, Path: p, Body: body, Scope: h.Name}
			if id := str(fm["id"]); id != "" { // a frontmatter id is the key in every format (linked copies share it)
				n.ID, n.Adopted = id, false
			}
			n.Kind = str(fm["kind"])
			if n.Kind == "" {
				n.Kind = spec.kindFor(filepath.ToSlash(rel))
			}
			if n.Kind == "" {
				n.Kind = "note"
			}
			n.Title, n.Summary, n.Status = titleOf(fm, body, p), summaryOf(fm, body), statusOf(fm)
			n.Date = dateOf(fm["date"])
			if n.Date == "" {
				n.Date = datePrefixRe.FindString(filepath.Base(p))
			}
			if n.Updated = dateOf(fm["modified"]); n.Updated == "" {
				n.Updated = mtimeDate(p)
			}
			n.AppliesTo, n.Labels, n.Sources = stringList(fm["applies_to"]), labelsOf(fm["labels"]), stringList(fm["sources"])
			n.ContentHash, n.StaleDays = hashBody(body), spec.staleDays(n.Kind)
			n.Copy = str(fm["copy"])
			if seen[n.Key()] {
				res.Skipped = append(res.Skipped, p+" (duplicate id "+n.ID+")")
				continue
			}
			seen[n.Key()] = true
			byName[strings.ToLower(strings.TrimSuffix(filepath.Base(p), ".md"))] = n.Key()
			res.Notes = append(res.Notes, n)
		}
	}
	for i := range res.Notes {
		n := &res.Notes[i]
		for _, m := range wikiRe.FindAllStringSubmatch(n.Body, -1) {
			target := strings.TrimSuffix(strings.ToLower(strings.TrimSpace(filepath.Base(m[1]))), ".md")
			if k, ok := byName[target]; ok && k != n.Key() {
				n.Links = append(n.Links, Link{Src: n.Key(), Dst: k, Type: "related"})
			}
		}
	}
	return res
}
