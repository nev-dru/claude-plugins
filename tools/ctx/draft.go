package main

import (
	"bytes"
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

// redraftLines is what the person should know about a new draft for a hub whose draft they accepted before; none when
// they accepted none. The new draft is a copy of that one, so it does not show the folders added since by itself.
func redraftLines(h Hub, draft string, text []byte, spec *HubSpec) []string {
	accepted, err := os.ReadFile(acceptedSpecPath(h.Name))
	if err != nil {
		return nil
	}
	var out []string
	if bytes.Equal(accepted, text) {
		out = append(out, "This is the draft you accepted, copied from "+acceptedSpecPath(h.Name)+". Edit the copy, then accept it with: ctx hub draft "+h.Name+" --accept")
	}
	if folders := undescribedFolders(h, spec); len(folders) > 0 {
		out = append(out, "Folders with notes that this draft does not describe: "+strings.Join(folders, ", "))
	}
	lost, err := lostTermsLine(h, draft, spec)
	if err != nil {
		lost = err.Error()
	}
	if lost != "" {
		out = append(out, "⚠ "+lost)
	}
	return out
}

func undescribedFolders(h Hub, spec *HubSpec) []string {
	exclude := append(append([]string{}, h.Exclude...), spec.Exclude...)
	var out []string
	for _, root := range h.Roots() {
		for _, p := range markdownFiles(root, exclude) {
			rel, _ := filepath.Rel(h.Root(), p)
			rel = filepath.ToSlash(rel)
			if folder := path.Dir(rel); folder != "." && spec.kindFor(rel) == "" {
				out = appendUnique(out, folder)
			}
		}
	}
	sort.Strings(out)
	return out
}

// lostTermsLine names the file with the terms that ctx would stop blocking if the person accepted this draft, and what
// to do. It gives a number and no term, because the terms are private. "" when the draft blocks them all.
func lostTermsLine(h Hub, draft string, spec *HubSpec) (string, error) {
	lost, err := draftOnlyTerms(h, spec.Block)
	if err != nil || len(lost) == 0 {
		return "", err
	}
	them := "it"
	if len(lost) > 1 {
		them = "them"
	}
	return fmt.Sprintf("the one you accepted before, %s, blocks %s that this one does not. To keep %s, copy %s to block: in %s, or delete that file and draft again. To let %s go, take %s out of %s",
		acceptedSpecPath(h.Name), countOf(len(lost), "term", "terms"), them, them, draft, them, them, acceptedSpecPath(h.Name)), nil
}
