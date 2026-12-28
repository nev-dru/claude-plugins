package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"text/tabwriter"
)

// hubOut is where hub commands print; tests leave it as stdout.
var hubOut io.Writer = os.Stdout

func hubCommand(args []string) error {
	if len(args) == 0 {
		return fmt.Errorf("usage: ctx hub list | new | add | set | remove | draft | path | default | show")
	}
	switch args[0] {
	case "list":
		return hubList()
	case "new":
		return hubNew(args[1:])
	case "add":
		return hubAdd(args[1:])
	case "set":
		return hubSet(args[1:])
	case "remove":
		return hubRemove(args[1:])
	case "draft":
		return hubDraft(args[1:])
	case "default":
		return hubDefault(args[1:])
	case "show":
		return hubShow(args[1:])
	case "path":
		if len(args) != 2 {
			return fmt.Errorf("usage: ctx hub path NAME")
		}
		hs, err := loadHubs()
		if err != nil {
			return err
		}
		h := findHub(hs, args[1])
		if h == nil {
			return fmt.Errorf("no hub named %s", args[1])
		}
		fmt.Fprintln(hubOut, h.resolved().Root())
		return nil
	}
	return fmt.Errorf("unknown hub command %q (list, new, add, set, remove, draft, path, default, show)", args[0])
}

func hubList() error {
	hs, err := loadHubs()
	if err != nil {
		return err
	}
	states := previousStates()
	w := tabwriter.NewWriter(hubOut, 0, 2, 2, ' ', 0)
	fmt.Fprintln(w, "NAME\tSOURCE\tMODE\tVISIBILITY\tCONFIRM\tVECTORS\tFORMAT\tSTATE")
	for _, raw := range hs {
		h := raw.resolved()
		src := shownAddress(h.Git)
		if h.Path != "" {
			src = h.Path
		}
		if h.Query != "" {
			src = "query: " + h.Query
		}
		if src == "" {
			src = "(code roots)"
		}
		fmt.Fprintf(w, "%s\t%s\t%s\t%s\t%s\t%v\t%s\t%s\n", h.Name, src, h.Mode, h.Visibility, h.Confirm, h.vectorsOn(), h.Format, states[h.Name].State)
	}
	if err := w.Flush(); err != nil {
		return err
	}
	resolved := make([]Hub, len(hs))
	for i, h := range hs {
		resolved[i] = h.resolved()
	}
	e := loadRegistryExtras()
	name, warn := defaultHub(resolved, e.DefaultHub)
	switch {
	case warn != "":
		fmt.Fprintln(hubOut, "⚠ "+warn)
	case name != "":
		fmt.Fprintln(hubOut, "default hub: "+name)
	default:
		fmt.Fprintln(hubOut, "default hub: none")
	}
	for _, w := range notFetchedWarnings(hs, states) {
		fmt.Fprintln(hubOut, "⚠ "+w)
	}
	for _, b := range badPatterns(e.Block) {
		fmt.Fprintln(hubOut, "⚠ block pattern in hubs.yaml does not compile (writes into team hubs are refused): "+b)
	}
	for _, h := range resolved {
		l, err := hubBlockList(h)
		if err != nil {
			fmt.Fprintln(hubOut, "⚠ writes into other team hubs are refused: "+err.Error())
		}
		for _, b := range badPatterns(l) {
			fmt.Fprintln(hubOut, "⚠ block pattern in "+h.Name+"'s HUB.md does not compile (writes into team hubs are refused): "+b)
		}
		for _, line := range []string{keptTermsLine(h), unusedSpecLine(h)} {
			if line != "" {
				fmt.Fprintln(hubOut, line)
			}
		}
	}
	return nil
}

func isGitURL(s string) bool {
	for _, p := range []string{"git@", "https://", "http://", "ssh://", "file://"} {
		if strings.HasPrefix(s, p) {
			return true
		}
	}
	return false
}

// detectFormat picks the reader for a folder ctx has not seen: its own HUB.md, today's team-hub layout, or a draft.
func detectFormat(root string) string {
	switch {
	case fileExists(filepath.Join(root, "HUB.md")):
		return "hub"
	case dirExists(filepath.Join(root, "entries")) && fileExists(filepath.Join(root, "kinds.yaml")):
		return "builtin:ctx-agent"
	}
	return "draft"
}

func defaultHubName(src string) string {
	base := strings.TrimSuffix(filepath.Base(strings.TrimRight(strings.ReplaceAll(src, ":", "/"), "/")), ".git")
	name := strings.Trim(strings.ToLower(slugRe.ReplaceAllString(base, "-")), "-")
	if len(name) > 40 {
		name = name[:40]
	}
	return name
}

func parseMap(s string) map[string]string {
	out := map[string]string{}
	for _, kv := range strings.Split(s, ",") {
		if k, v, ok := strings.Cut(strings.TrimSpace(kv), "="); ok {
			out[strings.TrimSpace(k)] = strings.TrimSpace(v)
		}
	}
	return out
}

const hubAddUsage = "usage: ctx hub add <git-url|path> [--name N] [--editable] [--path DIR] | ctx hub add --query '<cmd {q}>' --get '<cmd {id}>' --map id=…,title=… --name N"

func hubAdd(args []string) error {
	fs := flag.NewFlagSet("hub add", flag.ContinueOnError)
	name := fs.String("name", "", "")
	editable := fs.Bool("editable", false, "")
	visibility := fs.String("visibility", "", "")
	confirm := fs.String("confirm", "", "")
	vectors := fs.Bool("vectors", false, "")
	noVectors := fs.Bool("no-vectors", false, "")
	format := fs.String("format", "", "")
	branch := fs.String("branch", "", "")
	at := fs.String("path", "", "where to clone a git hub (default: managed under ~/.config/ctx/hubs)")
	query := fs.String("query", "", "")
	get := fs.String("get", "", "")
	mapF := fs.String("map", "", "")
	timeout := fs.String("timeout", "", "")
	flagArgs, pos := splitArgs(fs, args)
	if err := fs.Parse(flagArgs); err != nil {
		return err
	}
	for _, p := range pos {
		if strings.HasPrefix(p, "-") {
			return fmt.Errorf("unknown flag %s; %s", p, hubAddUsage)
		}
	}
	h := &Hub{Name: *name, Branch: *branch, Visibility: *visibility, Confirm: *confirm, Format: *format, Timeout: *timeout}
	if *editable {
		h.Mode = "editable"
	}
	if *vectors || *noVectors {
		v := *vectors
		h.Vectors = &v
	}
	switch {
	case *query != "":
		h.Query, h.Get, h.Map = *query, *get, parseMap(*mapF)
	case len(pos) == 1 && isGitURL(pos[0]):
		h.Git, h.Path = pos[0], *at
	case len(pos) == 1:
		abs, err := filepath.Abs(expandHome(pos[0]))
		if err != nil {
			return err
		}
		if !hasGlob(abs) && !dirExists(abs) {
			return fmt.Errorf("no folder at %s", abs)
		}
		h.Path = abs
	default:
		return fmt.Errorf("%s", hubAddUsage)
	}
	if h.Name == "" && len(pos) == 1 {
		h.Name = defaultHubName(pos[0])
	}
	unlock, err := lockHubAdd()
	if err != nil {
		return err
	}
	defer unlock()
	hs, err := loadHubs()
	if err != nil {
		return err
	}
	if h.Git != "" {
		// The same repository again, under the name and branch it has or under none: the registry stays as
		// the person left it. Another name or branch is a second hub they asked for.
		for _, o := range hs {
			if o.Git == "" || repoKey(o.Git) != repoKey(h.Git) {
				continue
			}
			or := o.resolved()
			if (*name == "" || *name == o.Name) && (*branch == "" || *branch == or.Branch) {
				fmt.Fprintf(hubOut, "hub %s already reads %s (%s, %s); nothing added\n", o.Name, shownAddress(o.Git), or.Mode, or.Visibility)
				return nil
			}
		}
	}
	if findHub(hs, h.Name) != nil {
		return fmt.Errorf("a hub named %s exists (ctx hub list)", h.Name)
	}
	if err := validateHub(h); err != nil {
		return err
	}
	r := h.resolved()
	if root := r.Root(); root != "" {
		for _, o := range hs {
			if o.resolved().Root() == root {
				return fmt.Errorf("hub %s already reads %s", o.Name, root)
			}
		}
	}
	if h.Git != "" {
		st := fetchHub(r)
		shown, why := shownAddress(h.Git), refusalWords(h.Git, r.Branch, st)
		switch st {
		case "ok":
		case "auth":
			return fmt.Errorf("could not clone %s: %s\nctx asks for no password of its own: git signs in with your SSH key or credential helper. See what git answers with: git ls-remote %s", shown, why, shown)
		case "no-branch":
			flags := ""
			if *editable {
				flags = " --editable"
			}
			return fmt.Errorf("could not clone %s: %s\nName the branch it has: ctx hub add %s --branch <name>%s", shown, why, shown, flags)
		case "host-key":
			return fmt.Errorf("could not clone %s: %s", shown, why)
		default:
			return fmt.Errorf("could not clone %s (%s)", shown, st)
		}
	}
	if h.Format == "" && h.Query == "" && !hasGlob(h.Path) {
		h.Format = detectFormat(r.Root())
	}
	if h.Format == "draft" {
		draft := filepath.Join(hubsDir(), h.Name+".draft.HUB.md")
		os.MkdirAll(hubsDir(), 0o755)
		text := draftHubSpec(h.resolved())
		if err := os.WriteFile(draft, []byte(text), 0o644); err != nil {
			return err
		}
		fmt.Fprintf(hubOut, "%s has no HUB.md; drafted one at %s:\n\n%s\nAccept it with: ctx hub draft %s --accept\n\n", h.Name, draft, text, h.Name)
	}
	if err := saveHubs(append(hs, h)); err != nil {
		return err
	}
	if _, err := syncHubs(syncOpts{Only: []string{h.Name}, Fetch: true, Force: true, Wait: true, NoVectors: true}); err != nil {
		return fmt.Errorf("hub %s is registered but not indexed yet: %w", h.Name, err)
	}
	r = h.resolved()
	fmt.Fprintf(hubOut, "added hub %s (%s, %s): %s\n", h.Name, r.Mode, r.Visibility, hubSummary())
	if r.vectorsOn() {
		fmt.Fprintln(hubOut, "keyword search works now; its vectors are built by the next ctx sync (the mod runs one every 5 minutes)")
	}
	return nil
}

func hubSet(args []string) error {
	if len(args) < 2 {
		return fmt.Errorf("usage: ctx hub set NAME key=value … (mode, visibility, confirm, vectors, format, branch, exclude, timeout, query, get)")
	}
	hs, err := loadHubs()
	if err != nil {
		return err
	}
	h := findHub(hs, args[0])
	if h == nil {
		return fmt.Errorf("no hub named %s", args[0])
	}
	for _, kv := range args[1:] {
		k, v, ok := strings.Cut(kv, "=")
		if !ok {
			return fmt.Errorf("%q is not key=value", kv)
		}
		switch k {
		case "mode":
			h.Mode = v
		case "visibility":
			h.Visibility = v
		case "confirm":
			h.Confirm = v
		case "format":
			h.Format = v
		case "branch":
			h.Branch = v
		case "timeout":
			h.Timeout = v
		case "query":
			h.Query = v
		case "get":
			h.Get = v
		case "exclude":
			h.Exclude = splitList(v)
		case "vectors":
			b, err := strconv.ParseBool(v)
			if err != nil {
				return fmt.Errorf("vectors=%s: want true or false", v)
			}
			h.Vectors = &b
		default:
			return fmt.Errorf("unknown key %q", k)
		}
	}
	if err := validateHub(h); err != nil {
		return err
	}
	if err := saveHubs(hs); err != nil {
		return err
	}
	if _, err := syncHubs(syncOpts{Force: true, Wait: true, NoVectors: true}); err != nil {
		return err
	}
	fmt.Fprintf(hubOut, "hub %s: %s\n", h.Name, strings.Join(args[1:], " "))
	return nil
}

func hubRemove(args []string) error {
	fs := flag.NewFlagSet("hub remove", flag.ContinueOnError)
	force := fs.Bool("force", false, "")
	flagArgs, pos := splitArgs(fs, args)
	if err := fs.Parse(flagArgs); err != nil {
		return err
	}
	if len(pos) != 1 {
		return fmt.Errorf("usage: ctx hub remove NAME [--force]")
	}
	hs, err := loadHubs()
	if err != nil {
		return err
	}
	h := findHub(hs, pos[0])
	if h == nil {
		return fmt.Errorf("no hub named %s", pos[0])
	}
	r := h.resolved()
	root := r.Root()
	// A managed clone goes with its hub; a hub at the user's own path is never deleted.
	deletes := root != "" && strings.HasPrefix(root, hubsDir()+string(filepath.Separator))
	// This comes before the question about uncommitted files: that refusal offers --force too, and the person would take
	// the offer without having read that notes wait.
	if deletes && r.Git != "" && isClone(root) && !*force {
		if err := refuseWhileWaiting(r); err != nil {
			return err
		}
	}
	if r.Mode == "editable" && r.Git != "" && isClone(root) && !*force {
		if out, _ := gitCmd(root, "status", "--porcelain"); out != "" {
			return fmt.Errorf("%s has uncommitted changes in %s; commit them or pass --force", r.Name, root)
		}
		if out, err := gitCmd(root, "log", "--oneline", "@{u}.."); err == nil && out != "" {
			return fmt.Errorf("%s has unpushed commits:\n%s\npush them or pass --force", r.Name, out)
		}
	}
	var keep []*Hub
	for _, o := range hs {
		if o.Name != h.Name {
			keep = append(keep, o)
		}
	}
	if err := saveHubs(keep); err != nil {
		return err
	}
	if deletes {
		os.RemoveAll(root)
	}
	for _, s := range []string{".notes.json", ".vex.db", ".vex.fp", ".HUB.md", ".draft.HUB.md", ".synced.HUB.md", ".fetched.HUB.md", ".fetched.block.yaml", ".query-state", ".waits.json"} {
		os.Remove(filepath.Join(hubsDir(), h.Name+s))
	}
	if _, err := syncHubs(syncOpts{Force: true, Wait: true, NoVectors: true}); err != nil {
		return err
	}
	fmt.Fprintf(hubOut, "removed hub %s\n", h.Name)
	return nil
}

// refuseWhileWaiting is the error that keeps h's folder while commits wait there that the hub does not have: nothing
// else holds them. The hub's mode does not matter, because a person can make a hub read-only while a note waits.
// A commit in a request does not count: the writer's branch on the host holds it. The kept commits and the ones a
// session has not published stand in one refusal, because it offers --force, which deletes both.
func refuseWhileWaiting(h Hub) error {
	held, err := readHeld(h)
	if err != nil {
		return fmt.Errorf("removing hub %s deletes %s, and ctx cannot tell which commits there its branch %s lacks: %w\nif the hub has another branch: ctx hub set %s branch=<name>\nor pass --force to delete what waits unseen",
			h.Name, h.Root(), h.Branch, err, h.Name)
	}
	unpublished, err := unpublishedCommits(h)
	if err != nil {
		return fmt.Errorf("removing hub %s deletes %s, and ctx cannot tell which commits wait in its checkouts under %s: %w\nor pass --force to delete what waits unseen",
			h.Name, h.Root(), filepath.Join(localCtxDir(), "promote"), err)
	}
	editable := ""
	if h.Mode != "editable" {
		editable = "ctx hub set " + h.Name + " mode=editable && "
	}
	n := 0
	var lines []string
	name := func(c heldCommit) {
		n++
		lines = append(lines, "  "+c.SHA[:7]+" "+c.Subject)
	}
	for _, c := range held {
		if c.Request == "" {
			name(c)
		}
	}
	if n > 0 {
		lines = append(lines, "push first: "+editable+"ctx-promote push "+h.Name)
	}
	for i, c := range unpublished {
		name(c)
		if i+1 < len(unpublished) && unpublished[i+1].Checkout == c.Checkout {
			continue // one command publishes the whole checkout
		}
		lines = append(lines, "the session that wrote this has not pushed yet: finish there, or",
			"publish first: "+editable+c.publish(h.Name))
	}
	if n == 0 {
		return nil
	}
	return fmt.Errorf("removing hub %s deletes its folder, which holds %s that the hub does not have:\n%s\nor pass --force to delete what waits", h.Name,
		countOf(n, "commit", "commits"), strings.Join(lines, "\n"))
}

func hubDraft(args []string) error {
	fs := flag.NewFlagSet("hub draft", flag.ContinueOnError)
	accept := fs.Bool("accept", false, "")
	commit := fs.String("commit", "", "checkout to write the accepted HUB.md into")
	flagArgs, pos := splitArgs(fs, args)
	if err := fs.Parse(flagArgs); err != nil {
		return err
	}
	if len(pos) != 1 {
		return fmt.Errorf("usage: ctx hub draft NAME [--accept | --commit DIR]")
	}
	hs, err := loadHubs()
	if err != nil {
		return err
	}
	h := findHub(hs, pos[0])
	if h == nil {
		return fmt.Errorf("no hub named %s", pos[0])
	}
	// Accepting one now would hold only until the next sync, which reads the hub by its own file again.
	if r := h.resolved(); ownSpecPath(r) != "" {
		how := ""
		if r.Format == "plain" || r.Format == "builtin:ctx-agent" {
			how = "; to read the hub by it: ctx hub set " + r.Name + " format=hub"
		}
		return fmt.Errorf("hub %s takes no draft: it has its own HUB.md (%s)%s", r.Name, ownSpecPath(r), how)
	}
	if *commit != "" {
		return hubDraftCommit(h, *commit)
	}
	draft := filepath.Join(hubsDir(), h.Name+".draft.HUB.md")
	if !fileExists(draft) {
		// A sample holds none of the person's own edits, and accepting it would take their block list out of force.
		text, err := os.ReadFile(acceptedSpecPath(h.Name))
		if err != nil && !os.IsNotExist(err) {
			return err
		}
		if len(text) == 0 {
			text = []byte(draftHubSpec(h.resolved()))
		}
		os.MkdirAll(hubsDir(), 0o755)
		if err := os.WriteFile(draft, text, 0o644); err != nil {
			return err
		}
	}
	b, _ := os.ReadFile(draft)
	spec, err := parseHubSpec(string(b))
	if !*accept {
		fmt.Fprintf(hubOut, "%s\n\n%s", draft, b)
		if err == nil {
			for _, l := range redraftLines(h.resolved(), draft, b, spec) {
				fmt.Fprintf(hubOut, "\n%s\n", l)
			}
		}
		return nil
	}
	if err != nil {
		return fmt.Errorf("the draft does not parse; fix %s first: %w", draft, err)
	}
	if lost, err := lostTermsLine(*h, draft, spec); err != nil {
		return fmt.Errorf("the draft is not accepted: %w", err)
	} else if lost != "" {
		return fmt.Errorf("the draft is not accepted: %s", lost)
	}
	if err := os.Rename(draft, acceptedSpecPath(h.Name)); err != nil {
		return err
	}
	h.Format = "local"
	if err := saveHubs(hs); err != nil {
		return err
	}
	if _, err := syncHubs(syncOpts{Force: true, Wait: true, NoVectors: true}); err != nil {
		return err
	}
	fmt.Fprintf(hubOut, "hub %s now reads with its HUB.md (kept at %s)\n", h.Name, acceptedSpecPath(h.Name))
	return nil
}

// hubDefault sets default_hub: where a personal item with no matching hub goes (hub routing spec §4.1).
func hubDefault(args []string) error {
	if len(args) != 1 {
		return fmt.Errorf("usage: ctx hub default NAME|none")
	}
	hs, err := loadHubs()
	if err != nil {
		return err
	}
	if args[0] != "none" {
		h := findHub(hs, args[0])
		if h == nil {
			return fmt.Errorf("no hub named %s", args[0])
		}
		if r := h.resolved(); !writableHub(r) {
			return fmt.Errorf("hub %s cannot take writes (%s)", r.Name, whyNotWritable(r))
		}
	}
	e := loadRegistryExtras()
	e.DefaultHub = args[0]
	if err := saveRegistryExtras(e); err != nil {
		return err
	}
	fmt.Fprintf(hubOut, "default hub: %s\n", args[0])
	return nil
}

// hubShow prints one hub for scripts (bin/ctx-promote): JSON, or one field as plain text.
func hubShow(args []string) error {
	fs := flag.NewFlagSet("hub show", flag.ContinueOnError)
	asJSON := fs.Bool("json", false, "")
	field := fs.String("field", "", "")
	flagArgs, pos := splitArgs(fs, args)
	if err := fs.Parse(flagArgs); err != nil {
		return err
	}
	if len(pos) != 1 {
		return fmt.Errorf("usage: ctx hub show NAME [--json | --field F]")
	}
	hs, err := loadHubs()
	if err != nil {
		return err
	}
	raw := findHub(hs, pos[0])
	if raw == nil {
		return fmt.Errorf("no hub named %s", pos[0])
	}
	h := raw.resolved()
	m := map[string]any{"name": h.Name, "root": h.Root(), "git": h.Git, "path": h.Path, "branch": h.Branch, "mode": h.Mode,
		"visibility": h.Visibility, "confirm": h.Confirm, "format": h.Format, "managed": h.Git != "" && h.Path == "",
		"main": h.Name == mainTeamHub(resolvedHubs())}
	if *field == "" || *field == "publish" { // it runs git, and bin/ctx-promote asks for the other fields one by one
		rule, err := publishRule(h)
		if err != nil && *field != "" {
			return err
		} else if err != nil {
			rule = "unreadable: " + err.Error()
		}
		m["publish"] = rule
	}
	if *field != "" {
		v, ok := m[*field]
		if !ok {
			return fmt.Errorf("unknown field %q (name, root, git, path, branch, mode, visibility, confirm, format, managed, main, publish)", *field)
		}
		fmt.Fprintln(hubOut, v)
		return nil
	}
	_ = asJSON // JSON is the default output
	b, _ := json.Marshal(m)
	fmt.Fprintln(hubOut, string(b))
	return nil
}

// hubDraftCommit writes an accepted draft HUB.md into an editable hub's checkout and lists it in the session's
// manifest, so ctx-promote commits it; the next sync switches the hub to format hub (planning ruling 5).
func hubDraftCommit(h *Hub, checkout string) error {
	r := h.resolved()
	if r.Mode != "editable" {
		return fmt.Errorf("hub %s is read-only", r.Name)
	}
	src := acceptedSpecPath(r.Name)
	if r.Format != "local" || !fileExists(src) {
		return fmt.Errorf("hub %s has no accepted draft (ctx hub draft %s --accept first)", r.Name, r.Name)
	}
	dst := filepath.Join(checkout, "HUB.md")
	if fileExists(dst) {
		return fmt.Errorf("%s already exists; it is never overwritten", dst)
	}
	b, err := os.ReadFile(src)
	if err != nil {
		return err
	}
	if err := os.WriteFile(dst, b, 0o644); err != nil {
		return err
	}
	d, err := pendingDir(placeSession())
	if err != nil {
		return err
	}
	if err := appendLines(filepath.Join(d, r.Name+".manifest"), "HUB.md\tdraft\t0"); err != nil {
		return err
	}
	fmt.Fprintf(hubOut, "wrote %s; commit and push it with ctx-promote (commit %s %s \"<message>\")\n", dst, r.Name, checkout)
	return nil
}
