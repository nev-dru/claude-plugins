package main

import (
	"fmt"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
)

func kindName(folder string) string {
	base := path.Base(folder)
	if strings.HasSuffix(base, "s") && len(base) > 3 {
		base = strings.TrimSuffix(base, "s")
	}
	return strings.ToLower(ruleSlug(base))
}

func filePattern(name string) string {
	if datePrefixRe.MatchString(name) {
		return "{date}-{slug}.md"
	}
	return "{slug}.md"
}

// draftHubSpec drafts a HUB.md for a hub that has none by sampling up to 200 of its files: each folder that holds
// notes becomes a kind, its most common filename pattern becomes `file`, properties in over 80% of its files become
// `require`, and [[wikilinks]] in over 10% of files set `links: wikilink`.
func draftHubSpec(h Hub) string {
	type folderStat struct {
		files    int
		props    map[string]int
		patterns map[string]int
	}
	folders := map[string]*folderStat{}
	total, wiki := 0, 0
	base := h.Root()
sample:
	for _, root := range h.Roots() {
		for _, p := range markdownFiles(root, h.Exclude) {
			if total >= 200 {
				break sample
			}
			if p == filepath.Join(base, "HUB.md") {
				continue
			}
			total++
			rel, _ := filepath.Rel(base, p)
			folder := path.Dir(filepath.ToSlash(rel))
			st := folders[folder]
			if st == nil {
				st = &folderStat{props: map[string]int{}, patterns: map[string]int{}}
				folders[folder] = st
			}
			st.files++
			st.patterns[filePattern(filepath.Base(p))]++
			b, _ := os.ReadFile(p)
			fm, body, _ := parseFrontmatter(string(b))
			for k := range fm {
				st.props[k]++
			}
			if wikiRe.MatchString(body) {
				wiki++
			}
		}
	}
	var b strings.Builder
	fmt.Fprintf(&b, "---\nhub: %s\nformat: 1\naudience: human\ndescription: 'CONFIRM: one line on what this hub holds'\n", h.Name)
	names := make([]string, 0, len(folders))
	for f := range folders {
		if f != "." {
			names = append(names, f)
		}
	}
	sort.Strings(names)
	used := map[string]bool{}
	if len(names) > 0 {
		b.WriteString("notes:\n")
	}
	for _, f := range names {
		st := folders[f]
		kind := kindName(f)
		if used[kind] {
			kind = strings.ToLower(ruleSlug(strings.ReplaceAll(f, "/", "-")))
		}
		used[kind] = true
		pattern, best := "{slug}.md", 0
		for p, n := range st.patterns {
			if n > best || (n == best && p < pattern) {
				pattern, best = p, n
			}
		}
		var req []string
		for prop, n := range st.props {
			if n*10 > st.files*8 {
				req = append(req, prop)
			}
		}
		sort.Strings(req)
		fmt.Fprintf(&b, "  %s: { folder: %q, file: %q, require: [%s] }\n", kind, f, pattern, strings.Join(req, ", "))
	}
	links := "id"
	if total > 0 && wiki*10 > total {
		links = "wikilink"
	}
	fmt.Fprintf(&b, "links: %s\n---\n# %s\n\nCONFIRM: what this hub is, who uses it, where to start.\n\n## Filing rules\n- CONFIRM: where new notes go.\n", links, h.Name)
	return b.String()
}
