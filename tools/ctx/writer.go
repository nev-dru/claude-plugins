package main

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
)

// PlanCopy is one hub's copy of a plan row (hub routing spec §5.2).
type PlanCopy struct {
	Hub    string         `json:"hub"`
	Kind   string         `json:"kind"`
	Title  string         `json:"title"`
	Body   string         `json:"body"`
	Fields map[string]any `json:"fields,omitempty"`
}

// writeTarget is a hub ready to take writes: its contract and the checkout files are written into.
type writeTarget struct {
	Hub   Hub
	Spec  *HubSpec            // hub format only
	Dir   string              // the checkout: the hub's folder or a promote worktree
	Kinds map[string][]string // kind → required fields
}

// renderedNote is one copy as it will be written.
type renderedNote struct {
	Hub, Rel, Content, ID, Kind, Title, Body string
	AppendRel, AppendLine                    string // the HUB.md append file and the line to add ("" when none)
}

var personalKinds = []string{"preference", "fact", "note"}

// reservedFields are written by ctx itself; a plan may not set them.
var reservedFields = map[string]bool{"id": true, "kind": true, "schema": true, "copy": true, "tier": true}

// agentFields are the kb/v1 properties a team entry may carry besides the ones ctx writes (schema.json).
var agentFields = []string{"summary", "status", "owners", "applies_to", "labels", "sources", "date", "supersedes", "related", "cites"}

func loadWriteTarget(h Hub, dir string) (writeTarget, error) {
	if !writableHub(h) {
		return writeTarget{}, fmt.Errorf("hub %s cannot take writes (%s)", h.Name, whyNotWritable(h))
	}
	if dir == "" {
		dir = h.Root()
	}
	t := writeTarget{Hub: h, Dir: dir, Kinds: map[string][]string{}}
	switch h.Format {
	case "builtin:ctx-agent":
		kinds := map[string]struct {
			Required []string `yaml:"required"`
		}{}
		b, err := os.ReadFile(filepath.Join(dir, "kinds.yaml"))
		if err != nil {
			return t, fmt.Errorf("hub %s: %w", h.Name, err)
		}
		if err := yaml.Unmarshal(b, &kinds); err != nil {
			return t, fmt.Errorf("hub %s: kinds.yaml: %w", h.Name, err)
		}
		for k, v := range kinds {
			t.Kinds[k] = append([]string{"summary", "owners"}, v.Required...)
		}
	case "builtin:ctx-personal":
		for _, k := range personalKinds {
			t.Kinds[k] = []string{"summary"}
		}
	case "hub":
		b, err := os.ReadFile(filepath.Join(dir, "HUB.md"))
		if err != nil {
			return t, fmt.Errorf("hub %s: %w", h.Name, err)
		}
		spec, err := parseHubSpec(string(b))
		if err != nil {
			return t, fmt.Errorf("hub %s: %w", h.Name, err)
		}
		t.Spec = spec
		for k, p := range spec.Notes {
			t.Kinds[k] = p.Require
		}
	}
	return t, nil
}

// normBody is the body as written and stamped: trimmed, ending in one newline.
func normBody(body string) string { return strings.TrimSpace(body) + "\n" }

func (t writeTarget) render(c PlanCopy, id, stamp string, taken map[string]bool, now time.Time) (renderedNote, error) {
	req, ok := t.Kinds[c.Kind]
	if !ok {
		kinds := make([]string, 0, len(t.Kinds))
		for k := range t.Kinds {
			kinds = append(kinds, k)
		}
		sort.Strings(kinds)
		return renderedNote{}, fmt.Errorf("kind %q has no place in hub %s (kinds: %s)", c.Kind, t.Hub.Name, strings.Join(kinds, ", "))
	}
	if strings.TrimSpace(c.Title) == "" {
		return renderedNote{}, fmt.Errorf("title is empty")
	}
	f := map[string]any{}
	for k, v := range c.Fields {
		if k == "title" { // a HUB.md lists title under require, so a plan may repeat it here
			if v != c.Title {
				return renderedNote{}, fmt.Errorf("fields.title differs from the copy's title: give the title once, beside kind")
			}
			continue
		}
		if reservedFields[k] {
			return renderedNote{}, fmt.Errorf("field %q is set by ctx", k)
		}
		f[k] = v
	}
	today := now.Format("2006-01-02")
	var pattern NotePattern
	if t.Spec != nil {
		pattern = t.Spec.Notes[c.Kind]
		if strings.Contains(pattern.Folder+pattern.File, "{date}") && isEmptyField(f["date"]) {
			f["date"] = today
		}
	}
	if t.Hub.Format == "builtin:ctx-personal" && isEmptyField(f["date"]) {
		f["date"] = today
	}
	if d, ok := f["date"]; ok && !isEmptyField(d) {
		if ds, isStr := d.(string); !isStr || !dateRe.MatchString(ds) {
			return renderedNote{}, fmt.Errorf("date must be YYYY-MM-DD, got %v", d)
		}
	}
	var missing []string
	for _, r := range req {
		if r == "title" {
			continue
		}
		if r == "date" && isEmptyField(f["date"]) {
			f["date"] = today
		}
		if isEmptyField(f[r]) {
			missing = append(missing, r)
		}
	}
	if len(missing) > 0 {
		return renderedNote{}, fmt.Errorf("missing field(s) %s for a %s in hub %s", strings.Join(missing, ", "), c.Kind, t.Hub.Name)
	}
	n := renderedNote{Hub: t.Hub.Name, ID: id, Kind: c.Kind, Title: c.Title, Body: normBody(c.Body)}
	var fm string
	var err error
	switch t.Hub.Format {
	case "builtin:ctx-agent":
		allowed := map[string]bool{}
		for _, k := range agentFields {
			allowed[k] = true
		}
		for k := range f {
			if !allowed[k] {
				return renderedNote{}, fmt.Errorf("field %q is not allowed in a team entry", k)
			}
		}
		if isEmptyField(f["status"]) {
			f["status"] = "active"
		}
		fm, err = orderedYAML([]kv{{"schema", "kb/v1"}, {"id", id}, {"kind", c.Kind}, {"title", c.Title}}, f, agentFields, stamp)
		n.Rel = filepath.Join("entries", id+".md")
	case "builtin:ctx-personal":
		fm, err = orderedYAML([]kv{{"schema", "kb/v1"}, {"id", id}, {"kind", c.Kind}, {"tier", "personal"}, {"title", c.Title}}, f, []string{"summary", "date"}, stamp)
		n.Rel = filepath.Join("entries", id+".md")
	case "hub":
		folder, err1 := fillPattern(pattern.Folder, f, c.Title, id)
		file, err2 := fillPattern(pattern.File, f, c.Title, id)
		if err1 != nil {
			return renderedNote{}, err1
		}
		if err2 != nil {
			return renderedNote{}, err2
		}
		if file == "" {
			file = slugOr(c.Title, id) + ".md"
		}
		n.Rel = uniqueRel(t, filepath.Join(folder, file), taken)
		fm, err = orderedYAML([]kv{{"id", id}, {"title", c.Title}}, f, pattern.Require, stamp)
		if a := t.Spec.Append[c.Kind]; a != "" {
			n.AppendRel, n.AppendLine = a, appendLine(t.Spec.Links, str(f["date"]), n.Rel, c.Title, id)
		}
	}
	if err != nil {
		return renderedNote{}, err
	}
	for _, rel := range []string{n.Rel, n.AppendRel} {
		if rel != "" && !filepath.IsLocal(rel) {
			return renderedNote{}, fmt.Errorf("path %s is outside hub %s's folder", rel, t.Hub.Name)
		}
	}
	n.Content = "---\n" + fm + "---\n" + n.Body
	return n, nil
}

func isEmptyField(v any) bool {
	switch x := v.(type) {
	case nil:
		return true
	case string:
		return strings.TrimSpace(x) == ""
	case []any:
		return len(x) == 0
	case []string:
		return len(x) == 0
	}
	return false
}

type kv struct {
	K string
	V any
}

// orderedYAML writes frontmatter with head first, then fields in order, then the remaining fields sorted, then
// the copy stamp. yaml.v3 nodes keep the order (a map would sort it).
func orderedYAML(head []kv, fields map[string]any, order []string, stamp string) (string, error) {
	root := &yaml.Node{Kind: yaml.MappingNode}
	add := func(k string, v any) error {
		var vn yaml.Node
		if err := vn.Encode(v); err != nil {
			return fmt.Errorf("field %s: %w", k, err)
		}
		root.Content = append(root.Content, &yaml.Node{Kind: yaml.ScalarNode, Value: k}, &vn)
		return nil
	}
	seen := map[string]bool{}
	for _, p := range head {
		if err := add(p.K, p.V); err != nil {
			return "", err
		}
		seen[p.K] = true
	}
	for _, k := range order {
		if v, ok := fields[k]; ok && !seen[k] {
			if err := add(k, v); err != nil {
				return "", err
			}
			seen[k] = true
		}
	}
	var rest []string
	for k := range fields {
		if !seen[k] {
			rest = append(rest, k)
		}
	}
	sort.Strings(rest)
	for _, k := range rest {
		if err := add(k, fields[k]); err != nil {
			return "", err
		}
	}
	if stamp != "" {
		if err := add("copy", stamp); err != nil {
			return "", err
		}
	}
	b, err := yaml.Marshal(root)
	return string(b), err
}

var placeholderRe = regexp.MustCompile(`\{([a-z_]+)\}`)

var dateRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)

// fillPattern fills a HUB.md folder or file pattern: {date}, {slug} (from the title, else the id), and any other
// {field} from the copy's fields, slugified. A placeholder with no value is an error naming it.
func fillPattern(p string, f map[string]any, title, id string) (string, error) {
	var missing []string
	out := placeholderRe.ReplaceAllStringFunc(p, func(m string) string {
		name := m[1 : len(m)-1]
		switch name {
		case "date":
			return str(f["date"])
		case "slug":
			return slugOr(title, id)
		}
		v := slugify(str(f[name]))
		if v == "" {
			missing = append(missing, name)
		}
		return v
	})
	if len(missing) > 0 {
		return "", fmt.Errorf("pattern %q needs field(s) %s", p, strings.Join(missing, ", "))
	}
	return filepath.FromSlash(out), nil
}

var slugDropRe = regexp.MustCompile(`[^a-z0-9]+`)

// slugify lower-cases, turns every run of other characters into one dash and trims to 60 characters.
func slugify(s string) string {
	s = strings.Trim(slugDropRe.ReplaceAllString(strings.ToLower(s), "-"), "-")
	if len(s) > 60 {
		s = strings.Trim(s[:60], "-")
	}
	return s
}

func slugOr(title, id string) string {
	if s := slugify(title); s != "" {
		return s
	}
	return strings.ToLower(id)
}

// uniqueRel adds -2, -3 … before the extension while the name exists in the checkout or this batch.
func uniqueRel(t writeTarget, rel string, taken map[string]bool) string {
	ext := filepath.Ext(rel)
	base := strings.TrimSuffix(rel, ext)
	cand := rel
	for i := 2; fileExists(filepath.Join(t.Dir, cand)) || taken[t.Hub.Name+"/"+cand]; i++ {
		cand = fmt.Sprintf("%s-%d%s", base, i, ext)
	}
	return cand
}

// appendLine is the line added to a HUB.md append file (a timeline): a wikilink when the hub links that way.
func appendLine(links, date, rel, title, id string) string {
	if links == "wikilink" {
		return fmt.Sprintf("- %s [[%s]] %s", date, strings.TrimSuffix(filepath.Base(rel), ".md"), title)
	}
	return fmt.Sprintf("- %s %s (%s)", date, title, id)
}
