// ctx/hubs.go
package main

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/bmatcuk/doublestar/v4"
	"gopkg.in/yaml.v3"
)

// Hub is one entry in ~/.config/ctx/hubs.yaml: where a hub lives and this user's relationship to it
// (spec §4.1). What the hub owns — its format, audience and coverage — is in its HUB.md, not here.
type Hub struct {
	Name       string            `yaml:"-"`
	Git        string            `yaml:"git,omitempty"`
	Path       string            `yaml:"path,omitempty"`
	Branch     string            `yaml:"branch,omitempty"`
	Mode       string            `yaml:"mode,omitempty"`       // read-only | editable
	Visibility string            `yaml:"visibility,omitempty"` // private | team
	Confirm    string            `yaml:"confirm,omitempty"`    // never | before-sharing | every-change (default by visibility: private never, team before-sharing)
	Vectors    *bool             `yaml:"vectors,omitempty"`
	Format     string            `yaml:"format,omitempty"` // hub | local | draft | plain | query | builtin:<name>
	Exclude    []string          `yaml:"exclude,omitempty"`
	Query      string            `yaml:"query,omitempty"` // query hubs: a command with {q}
	Get        string            `yaml:"get,omitempty"`   // query hubs: a command with {id}
	Map        map[string]string `yaml:"map,omitempty"`   // query hubs: JSON field per card field
	Timeout    string            `yaml:"timeout,omitempty"`
}

type hubsFile struct {
	DefaultHub string          `yaml:"default_hub,omitempty"`
	Block      []string        `yaml:"block,omitempty"`
	Hubs       map[string]*Hub `yaml:"hubs"`
}

// registryExtras are hubs.yaml's top-level settings besides the hubs (hub routing spec §4.1).
type registryExtras struct {
	DefaultHub string   // "" (personal when usable), "none", or a hub name
	Block      []string // the user's own block patterns (RE2), for writes into team-visibility hubs
}

// loadRegistryExtras reads the top-level settings; zero when the registry is missing or unreadable.
func loadRegistryExtras() registryExtras {
	b, err := os.ReadFile(hubsPath())
	if err != nil {
		return registryExtras{}
	}
	var f hubsFile
	if yaml.Unmarshal(b, &f) != nil {
		return registryExtras{}
	}
	return registryExtras{DefaultHub: f.DefaultHub, Block: f.Block}
}

// saveRegistryExtras rewrites the top-level settings and keeps the hubs as they are.
func saveRegistryExtras(e registryExtras) error {
	hs, err := loadHubs()
	if err != nil {
		return err
	}
	return writeRegistry(hs, e)
}

var hubNameRe = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{0,39}$`)

// reservedHubNames would make a key ambiguous with another target (source:<name> in ctx feedback).
var reservedHubNames = map[string]bool{"source": true}

var knownFormats = map[string]bool{"hub": true, "local": true, "draft": true, "plain": true, "query": true,
	"builtin:ctx-agent": true, "builtin:ctx-personal": true, "builtin:claude-memory": true, "builtin:repo-docs": true}

func hubsPath() string { return filepath.Join(localCtxDir(), "hubs.yaml") }

// hubsDir holds managed clones, notes caches, vector databases, drafted HUB.md files and query-hub state.
func hubsDir() string { return filepath.Join(localCtxDir(), "hubs") }

func expandHome(p string) string {
	if p == "~" || strings.HasPrefix(p, "~/") {
		home, _ := os.UserHomeDir()
		return filepath.Join(home, strings.TrimPrefix(p, "~"))
	}
	return p
}

func hasGlob(p string) bool { return strings.ContainsAny(p, "*?[{") }

// globBase is the directory part of p before its first wildcard (p itself when it has none).
func globBase(p string) string {
	if !hasGlob(p) {
		return filepath.Clean(p)
	}
	base := p[:strings.IndexAny(p, "*?[{")]
	if strings.HasSuffix(base, "/") {
		return filepath.Clean(base)
	}
	return filepath.Dir(base)
}

func fileExists(p string) bool { st, err := os.Stat(p); return err == nil && !st.IsDir() }
func dirExists(p string) bool  { st, err := os.Stat(p); return err == nil && st.IsDir() }

// resolved returns a copy with every default filled in. The registry file keeps only what the user set.
func (h Hub) resolved() Hub {
	r := h
	if r.Query != "" {
		r.Mode, r.Format = "read-only", "query"
		off := false
		r.Vectors = &off
		if r.Timeout == "" {
			r.Timeout = "4s"
		}
	}
	if r.Branch == "" {
		r.Branch = "main"
	}
	if r.Mode == "" {
		r.Mode = "read-only"
	}
	if r.Visibility == "" {
		r.Visibility = "private"
		if r.Git != "" {
			r.Visibility = "team"
		}
	}
	if r.Confirm == "" {
		r.Confirm = "before-sharing" // team-visible: one push question before teammates see it (hub routing spec §8)
		if r.Visibility == "private" {
			r.Confirm = "never"
		}
	}
	if r.Vectors == nil {
		v := r.Visibility == "private"
		r.Vectors = &v
	}
	if r.Format == "" {
		switch {
		case r.Path != "" && hasGlob(r.Path):
			r.Format = "plain"
		case r.Root() != "" && fileExists(filepath.Join(r.Root(), "HUB.md")):
			r.Format = "hub"
		default:
			r.Format = "draft"
		}
	}
	return r
}

func (h Hub) vectorsOn() bool { return h.Vectors != nil && *h.Vectors }

// Root is the hub's folder: its path (for a glob, the part before the first wildcard), else the managed clone.
func (h Hub) Root() string {
	if h.Path != "" {
		return globBase(expandHome(h.Path))
	}
	if h.Git != "" {
		return filepath.Join(hubsDir(), h.Name)
	}
	return ""
}

// Roots lists the folders the hub reads: its root, or every directory its glob matches.
func (h Hub) Roots() []string {
	if h.Path == "" || !hasGlob(h.Path) {
		if r := h.Root(); r != "" && dirExists(r) {
			return []string{r}
		}
		return nil
	}
	matches, _ := doublestar.FilepathGlob(expandHome(h.Path))
	var out []string
	for _, m := range matches {
		if dirExists(m) {
			out = append(out, m)
		}
	}
	sort.Strings(out)
	return out
}

func validateHub(h *Hub) error {
	if !hubNameRe.MatchString(h.Name) || reservedHubNames[h.Name] {
		return fmt.Errorf("hub name %q: use lowercase letters, digits and dashes (and not \"source\")", h.Name)
	}
	if h.Query != "" && (h.Git != "" || h.Path != "") {
		return fmt.Errorf("hub %s: a query hub takes no git or path", h.Name)
	}
	if h.Query == "" && h.Git == "" && h.Path == "" && h.Format != "builtin:repo-docs" {
		return fmt.Errorf("hub %s: needs git, path or query", h.Name)
	}
	check := func(field, v string, ok ...string) error {
		if v == "" {
			return nil
		}
		for _, o := range ok {
			if v == o {
				return nil
			}
		}
		return fmt.Errorf("hub %s: %s must be one of %s, got %q", h.Name, field, strings.Join(ok, ", "), v)
	}
	if err := check("mode", h.Mode, "read-only", "editable"); err != nil {
		return err
	}
	if err := check("visibility", h.Visibility, "private", "team"); err != nil {
		return err
	}
	if err := check("confirm", h.Confirm, "never", "before-sharing", "every-change"); err != nil {
		return err
	}
	if h.Format != "" && !knownFormats[h.Format] {
		return fmt.Errorf("hub %s: unknown format %q", h.Name, h.Format)
	}
	if h.Timeout != "" {
		if _, err := time.ParseDuration(h.Timeout); err != nil {
			return fmt.Errorf("hub %s: timeout %q: %w", h.Name, h.Timeout, err)
		}
	}
	if h.Query != "" {
		if h.Mode == "editable" {
			return fmt.Errorf("hub %s: a query hub is always read-only", h.Name)
		}
		if h.Map["id"] == "" || h.Map["title"] == "" {
			return fmt.Errorf("hub %s: map needs id and title fields", h.Name)
		}
	}
	return nil
}

// loadHubs reads the registry, writing the first-run registry when there is none (spec §9).
func loadHubs() ([]*Hub, error) {
	b, err := os.ReadFile(hubsPath())
	if os.IsNotExist(err) {
		hs := defaultHubs()
		if err := saveHubs(hs); err != nil {
			return nil, err
		}
		return hs, nil
	}
	if err != nil {
		return nil, err
	}
	var f hubsFile
	if err := yaml.Unmarshal(b, &f); err != nil {
		return nil, fmt.Errorf("%s: %w", hubsPath(), err)
	}
	var out []*Hub
	for name, h := range f.Hubs {
		if h == nil {
			h = &Hub{}
		}
		h.Name = name
		if err := validateHub(h); err != nil {
			return nil, fmt.Errorf("%s: %w", hubsPath(), err)
		}
		out = append(out, h)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out, nil
}

// saveHubs writes the registry atomically (temp file, then rename), keeping its top-level settings.
func saveHubs(hs []*Hub) error { return writeRegistry(hs, loadRegistryExtras()) }

func writeRegistry(hs []*Hub, e registryExtras) error {
	f := hubsFile{DefaultHub: e.DefaultHub, Block: e.Block, Hubs: map[string]*Hub{}}
	for _, h := range hs {
		f.Hubs[h.Name] = h
	}
	b, err := yaml.Marshal(f)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(localCtxDir(), 0o755); err != nil {
		return err
	}
	text := "# ctx hubs on this machine. Edit with `ctx hub add|set|remove|default`; `ctx hub list` shows them.\n" + string(b)
	tmp := hubsPath() + ".tmp"
	if err := os.WriteFile(tmp, []byte(text), 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, hubsPath())
}

func findHub(hs []*Hub, name string) *Hub {
	for _, h := range hs {
		if h.Name == name {
			return h
		}
	}
	return nil
}

// resolvedHubs is the registry with defaults filled in; nil when it cannot be read (search still works).
func resolvedHubs() []Hub {
	hs, err := loadHubs()
	if err != nil {
		return nil
	}
	out := make([]Hub, len(hs))
	for i, h := range hs {
		out[i] = h.resolved()
	}
	return out
}

// defaultHubs is the first-run registry: the personal layer, Claude memory, repo research, each personal vex
// source as a query hub, and a team hub when the config names a hub checkout (hub_dir) that has an origin.
// ctx names no repository of its own, so without that checkout a first run registers no team hub.
func defaultHubs() []*Hub {
	hs := []*Hub{
		{Name: "personal", Path: "~/.config/ctx/local", Mode: "editable", Format: "builtin:ctx-personal"},
		{Name: "claude-memory", Path: "~/.claude/projects/*/memory", Format: "builtin:claude-memory"},
		{Name: "repo-docs", Format: "builtin:repo-docs"},
	}
	if u := teamRemote(loadConfig()); u != "" {
		hs = append(hs, &Hub{Name: "team", Git: u, Mode: "editable", Format: "builtin:ctx-agent"})
	}
	hs = append(hs, vexSourceHubs()...)
	sort.Slice(hs, func(i, j int) bool { return hs[i].Name < hs[j].Name })
	return hs
}

// teamRemote is the origin of the hub checkout the config names (hub_dir); "" when none is set or it has no
// origin. The empty hub_dir is checked first because git -C "" would answer for the working directory.
func teamRemote(c config) string {
	if c.HubDir == "" {
		return ""
	}
	return git(c.HubDir, "remote", "get-url", "origin")
}

var vexDBRe = regexp.MustCompile(`--db\s+(\S+)`)

// vexSourceHubs turns each personal source answered by `vex … search` into a query hub. sources.yaml is not
// edited: a registered hub of the same name shadows the source.
func vexSourceHubs() []*Hub {
	b, err := os.ReadFile(filepath.Join(localCtxDir(), "sources.yaml"))
	if err != nil {
		return nil
	}
	var srcs map[string]sourceSpec
	if yaml.Unmarshal(b, &srcs) != nil {
		return nil
	}
	var out []*Hub
	for _, name := range sortedNames(srcs) {
		s := srcs[name]
		if s.Requires != "vex" || !hubNameRe.MatchString(name) || reservedHubNames[name] {
			continue
		}
		howto := s.Howto
		if howto == "" {
			howto = filepath.Join("howto", name+".md")
		}
		db := ""
		if hb, err := os.ReadFile(filepath.Join(localCtxDir(), howto)); err == nil {
			if m := vexDBRe.FindStringSubmatch(string(hb)); m != nil {
				db = "--db " + m[1] + " "
			}
		}
		out = append(out, &Hub{Name: name,
			Query: "vex " + db + "search --json --limit 8 {q}",
			Get:   "vex " + db + "search --json --chunk {id}",
			Map:   map[string]string{"id": "chunk_id", "title": "title", "summary": "text", "path": "path"}})
	}
	return out
}

// writableHub: editable, and its format says where each kind of note lives (hub routing spec §4.2). A plain or
// draft hub, or one whose accepted HUB.md is still only local, takes no writes until a HUB.md is in the hub.
func writableHub(h Hub) bool {
	if h.Mode != "editable" {
		return false
	}
	switch h.Format {
	case "hub", "builtin:ctx-agent", "builtin:ctx-personal":
		return true
	}
	return false
}

// whyNotWritable says why writableHub is false, for refusals and warnings.
func whyNotWritable(h Hub) string {
	switch {
	case h.Mode != "editable":
		return "read-only"
	case (h.Format == "draft" || h.Format == "local") && ownSpecPath(h) != "":
		return "its HUB.md is new here: run ctx sync"
	case h.Format == "plain" && ownSpecPath(h) != "":
		return "ctx reads it as plain, not by its own HUB.md: run ctx hub set " + h.Name + " format=hub"
	case h.Format == "local":
		return "its HUB.md is only local: run ctx hub draft " + h.Name + " --commit <checkout>"
	case h.Format == "plain" || h.Format == "draft":
		return "no HUB.md says where notes go: accept a draft first (ctx hub draft " + h.Name + ")"
	}
	return "format " + h.Format + " takes no writes"
}

// unusedSpecLine says how to read a hub by its own HUB.md when its format does not: the person set it to plain, or it
// was added in the older team layout. Such a layout works without the file, which may hold only a block list or a
// publish rule, so there the line needs a file that says where notes go. "" when there is nothing to say.
func unusedSpecLine(h Hub) string {
	if h.Format != "plain" && h.Format != "builtin:ctx-agent" || ownSpecPath(h) == "" {
		return ""
	}
	byFile := h
	byFile.Format = "hub"
	if spec := hubSpecQuiet(byFile); h.Format != "plain" && (spec == nil || len(spec.Notes) == 0) {
		return ""
	}
	return fmt.Sprintf("hub %s has its own HUB.md, and ctx reads the hub as %s: only the file's block list and publish rule count. To read the hub by the file: ctx hub set %s format=hub", h.Name, h.Format, h.Name)
}

// keptTermsLine names what ctx still blocks of a draft that the hub's own HUB.md replaced, and where to change it. It
// gives a number and no term, because the terms are private. "" when there is nothing to say.
func keptTermsLine(h Hub) string {
	if h.Format == "local" { // the draft is what ctx reads the hub by
		return ""
	}
	own, err := ownBlockList(h)
	if err != nil {
		return ""
	}
	kept, err := draftOnlyTerms(h, own)
	if err != nil || len(kept) == 0 {
		return ""
	}
	them := "it"
	if len(kept) > 1 {
		them = "them"
	}
	return fmt.Sprintf("%s still may not leave hub %s: the draft you accepted lists %s, and the hub's own HUB.md does not. To change that, edit or delete %s",
		countOf(len(kept), "term", "terms"), h.Name, them, acceptedSpecPath(h.Name))
}

// defaultHub resolves default_hub: unset means personal when it is registered and writable; "none" disables
// it; a named hub that is unknown or cannot take writes gives no default and a warning.
func defaultHub(hs []Hub, setting string) (string, string) {
	if setting == "none" {
		return "", ""
	}
	name := setting
	if name == "" {
		name = "personal"
	}
	for _, h := range hs {
		if h.Name != name {
			continue
		}
		if writableHub(h) {
			return name, ""
		}
		if setting == "" {
			return "", ""
		}
		return "", fmt.Sprintf("default_hub %s is %s; no default hub (ctx hub default <name|none>)", name, whyNotWritable(h))
	}
	if setting == "" {
		return "", ""
	}
	return "", fmt.Sprintf("default_hub %s is not a registered hub; no default hub (ctx hub default <name|none>)", name)
}

// mainTeamHub is the builtin:ctx-agent hub named team, else the only ctx-agent hub; "" when there is none or
// several without a "team" (hub routing spec §2).
func mainTeamHub(hs []Hub) string {
	var agents []string
	for _, h := range hs {
		if h.Format != "builtin:ctx-agent" {
			continue
		}
		if h.Name == "team" {
			return "team"
		}
		agents = append(agents, h.Name)
	}
	if len(agents) == 1 {
		return agents[0]
	}
	return ""
}

// badPatterns lists the patterns that do not compile, each with its error.
func badPatterns(list []string) []string {
	var out []string
	for _, p := range list {
		if _, err := regexp.Compile(p); err != nil {
			out = append(out, p+": "+err.Error())
		}
	}
	return out
}

// registeredHubs is the registry with defaults filled in, or nil when there is none yet. Unlike resolvedHubs it
// never writes the first-run registry: status runs on every prompt and in tests that must not create files.
func registeredHubs() []Hub {
	if !fileExists(hubsPath()) {
		return nil
	}
	return resolvedHubs()
}
