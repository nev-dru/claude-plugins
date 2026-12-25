package main

import (
	"database/sql"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/oklog/ulid/v2"
	"gopkg.in/yaml.v3"
)

// PlanRow is one accepted row of plan.json (hub routing spec §5.2).
type PlanRow struct {
	Key       string      `json:"key"`
	Op        string      `json:"op"` // new | update | supersede | dispute
	Target    string      `json:"target,omitempty"`
	Copies    []PlanCopy  `json:"copies"`
	Confirmed bool        `json:"confirmed,omitempty"` // the user named this row: widen and every-change pass
	Redact    []string    `json:"redact,omitempty"`    // fingerprints whose match becomes <redacted>
	Allows    []PlanAllow `json:"allows,omitempty"`
}

// PlanAllow clears one hit, by fingerprint, with the user's reason (it goes into the commit trailer).
type PlanAllow struct {
	Fingerprint string `json:"fingerprint"`
	Reason      string `json:"reason"`
}

type refusal struct {
	Key    string `json:"key"`
	Reason string `json:"reason"`
}

type applyResult struct {
	Written  map[string][]string `json:"written"` // hub → paths relative to its checkout
	Refused  []refusal           `json:"refused,omitempty"`
	Skipped  []refusal           `json:"skipped,omitempty"` // unattended runs: widening rows left for an interactive review
	Warnings []string            `json:"warnings,omitempty"`
}

type applyEnv struct {
	PendingDir string            // the session folder: manifests and trailers go here
	Dirs       map[string]string // hub → checkout (a promote worktree); default: the hub's folder
	Review     bool              // an unattended run (CTX_REVIEW)
	Now        time.Time
}

// afterApply refreshes the index for written hubs that have no git step (the personal hub); tests set a no-op.
var afterApply = func(hubs []string) {
	for _, h := range hubs {
		runDetached("refresh.log", "sync", "--hub", h, "--no-views")
	}
}

// skipRow marks a row an unattended run leaves for the next interactive review.
type skipRow struct{ reason string }

func (s skipRow) Error() string { return s.reason }

type pendingWrite struct{ Hub, Dir, Rel, Content string }

type rowPlan struct {
	writes   []pendingWrite
	trailers map[string][]string // hub → trailer lines
	widened  map[string]bool     // hub → this row widens into it (confirmed)
}

type applier struct {
	db       *sql.DB
	hubs     []Hub
	byName   map[string]Hub
	extras   registryExtras
	main     string
	env      applyEnv
	taken    map[string]bool
	warnings []string
}

// placeApply writes each accepted row's copies, all or nothing per row (hub routing spec §5.2). A refused row
// writes nothing and the others go ahead; the error is only for a hub lock another session holds.
func placeApply(db *sql.DB, hubs []Hub, extras registryExtras, rows []PlanRow, env applyEnv) (applyResult, error) {
	a := &applier{db: db, hubs: hubs, byName: map[string]Hub{}, extras: extras, main: mainTeamHub(hubs), env: env, taken: map[string]bool{}}
	for _, h := range hubs {
		a.byName[h.Name] = h
	}
	res := applyResult{Written: map[string][]string{}}
	for _, n := range planHubs(rows) {
		unlock, err := hubLock(n)
		if err != nil {
			return res, err
		}
		defer unlock()
	}
	var refresh []string
	for _, r := range rows {
		p, err := a.row(r)
		if err == nil {
			err = writeAll(p.writes)
		}
		var sk skipRow
		switch {
		case errors.As(err, &sk):
			res.Skipped = append(res.Skipped, refusal{r.Key, sk.reason})
			continue
		case err != nil:
			res.Refused = append(res.Refused, refusal{r.Key, err.Error()})
			continue
		}
		for _, w := range p.writes {
			a.taken[w.Hub+"/"+w.Rel] = true
			res.Written[w.Hub] = appendUnique(res.Written[w.Hub], w.Rel)
			flag := "0"
			if p.widened[w.Hub] {
				flag = "1"
			}
			appendLines(filepath.Join(env.PendingDir, w.Hub+".manifest"), w.Rel+"\t"+r.Key+"\t"+flag)
			if h := a.byName[w.Hub]; h.Git == "" && !isClone(w.Dir) {
				refresh = appendUnique(refresh, w.Hub)
			}
		}
		for hub, lines := range p.trailers {
			appendLines(filepath.Join(env.PendingDir, hub+".trailers"), lines...)
		}
	}
	res.Warnings = a.warnings
	if len(refresh) > 0 {
		afterApply(refresh)
	}
	return res, nil
}

// planHubs names every hub a plan touches (copies and targets), sorted so two sessions lock in the same order.
func planHubs(rows []PlanRow) []string {
	set := map[string]bool{}
	for _, r := range rows {
		for _, c := range r.Copies {
			set[c.Hub] = true
		}
		if i := strings.IndexAny(r.Target, "/:"); i > 0 {
			set[r.Target[:i]] = true
		}
	}
	var out []string
	for n := range set {
		if n != "" {
			out = append(out, n)
		}
	}
	sort.Strings(out)
	return out
}

type noteRef struct{ Hub, ID, Path string }

// lookup finds a target note and every hub holding a stamped copy of it.
func (a *applier) lookup(key string) (noteRef, []noteRef, error) {
	var t noteRef
	if err := a.db.QueryRow(`SELECT hub, id, COALESCE(path,'') FROM entries WHERE key = ?`, key).Scan(&t.Hub, &t.ID, &t.Path); err != nil {
		return t, nil, fmt.Errorf("no note %s", key)
	}
	holders := []noteRef{t}
	rows, err := a.db.Query(`SELECT hub, id, COALESCE(path,'') FROM entries WHERE id = ? AND COALESCE(copy,'') <> '' AND hub <> ?`, t.ID, t.Hub)
	if err != nil {
		return t, nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var n noteRef
		if rows.Scan(&n.Hub, &n.ID, &n.Path) == nil {
			holders = append(holders, n)
		}
	}
	return t, holders, nil
}

// checkout is where a hub's files are written: a --dir worktree, else the hub's own folder. A managed clone is
// never written directly: its changes go through a promote worktree.
func (a *applier) checkout(h Hub) (string, error) {
	if d := a.env.Dirs[h.Name]; d != "" {
		return d, nil
	}
	if h.Git != "" && h.Path == "" {
		return "", fmt.Errorf("hub %s is a managed clone: write into a promote worktree (ctx-promote start %s, then --dir %s=<worktree>)", h.Name, h.Name, h.Name)
	}
	return h.Root(), nil
}

// relIn is a target note's path inside a checkout: the same path relative to the hub's root.
func (a *applier) relIn(n noteRef) (string, error) {
	h := a.byName[n.Hub]
	rel, err := filepath.Rel(h.Root(), n.Path)
	if err != nil || strings.HasPrefix(rel, "..") {
		return "", fmt.Errorf("note %s/%s is not under hub %s's folder", n.Hub, n.ID, n.Hub)
	}
	return rel, nil
}

// dirtyFile: the user has uncommitted changes to rel in their own checkout (promote worktrees are ctx's own).
// Files ctx wrote this session (this apply, or an earlier one listed in the hub's manifest) are its own, not the
// user's: a second row to a hub with a timeline must not be refused by the first row's line.
func (a *applier) dirtyFile(hub, dir, rel string) bool {
	if a.taken[hub+"/"+rel] || a.inManifest(hub, rel) {
		return false
	}
	if !isClone(dir) || strings.HasPrefix(dir, filepath.Join(localCtxDir(), "promote")+string(filepath.Separator)) {
		return false
	}
	out, err := gitCmd(dir, "status", "--porcelain", "--", rel)
	return err == nil && out != ""
}

func (a *applier) row(r PlanRow) (rowPlan, error) {
	p := rowPlan{trailers: map[string][]string{}, widened: map[string]bool{}}
	if r.Op == "" {
		r.Op = "new"
	}
	switch r.Op {
	case "new", "update", "supersede", "dispute":
	default:
		return p, fmt.Errorf("op must be new, update, supersede or dispute, got %q", r.Op)
	}
	if len(r.Copies) == 0 {
		return p, fmt.Errorf("no copies")
	}
	seen := map[string]bool{}
	for _, c := range r.Copies {
		if seen[c.Hub] {
			return p, fmt.Errorf("hub %s appears twice in row %s", c.Hub, r.Key)
		}
		seen[c.Hub] = true
		if _, ok := a.byName[c.Hub]; !ok {
			return p, fmt.Errorf("no hub named %s", c.Hub)
		}
	}
	if a.env.Review {
		for _, c := range r.Copies {
			if c.Hub != a.main {
				return p, fmt.Errorf("unattended runs write only to the main team hub (%s), not %s", a.main, c.Hub)
			}
		}
		if r.Confirmed || len(r.Allows) > 0 {
			return p, fmt.Errorf("unattended runs cannot confirm or allow anything; leave it for an interactive review")
		}
	}
	allowed := map[string]string{}
	for _, al := range r.Allows {
		allowed[al.Fingerprint] = al.Reason
	}
	var target noteRef
	var holders []noteRef
	if r.Op != "new" {
		var err error
		if target, holders, err = a.lookup(r.Target); err != nil {
			return p, err
		}
		if a.env.Review {
			for _, h := range holders {
				if h.Hub != a.main {
					return p, fmt.Errorf("unattended runs change notes held only by the main team hub; leave row %s for an interactive review", r.Key)
				}
			}
		}
	}
	if r.Op == "dispute" {
		return p, a.dispute(r, target, allowed, &p)
	}
	id := ulid.Make().String()
	if r.Op == "update" {
		id = target.ID
		for _, h := range holders {
			if writableHub(a.byName[h.Hub]) && !seen[h.Hub] {
				return p, fmt.Errorf("update needs a copy for hub %s, which holds this note", h.Hub)
			}
		}
	}
	gen := ""
	if len(r.Copies) > 1 || r.Op == "update" && len(holders) > 1 {
		gen = ulid.Make().String()
	}
	for _, c := range r.Copies {
		if r.Op == "supersede" {
			f := map[string]any{}
			for k, v := range c.Fields {
				f[k] = v
			}
			f["supersedes"] = []any{target.ID}
			c.Fields = f
		}
		var rel string
		if r.Op == "update" {
			for _, h := range holders {
				if h.Hub == c.Hub {
					var err error
					if rel, err = a.relIn(h); err != nil {
						return p, err
					}
				}
			}
		}
		if err := a.copyWrites(r, c, id, gen, rel, allowed, &p); err != nil {
			return p, err
		}
	}
	if r.Op == "supersede" {
		return p, a.editTarget(target, map[string]any{"status": "deprecated"}, "", "", r, allowed, &p)
	}
	return p, nil
}

// copyWrites renders, redacts, scans and checks one copy, adding its file (and append line) to the row's writes.
func (a *applier) copyWrites(r PlanRow, c PlanCopy, id, gen, rel string, allowed map[string]string, p *rowPlan) error {
	h := a.byName[c.Hub]
	dir, err := a.checkout(h)
	if err != nil {
		return err
	}
	wt, err := loadWriteTarget(h, dir)
	if err != nil {
		return err
	}
	st := newScanTarget(h, a.hubs, a.extras.Block)
	render := func(c PlanCopy) (renderedNote, error) {
		stamp := ""
		if gen != "" {
			stamp = copyStamp(gen, normBody(c.Body))
		}
		n, err := wt.render(c, id, stamp, a.taken, a.env.Now)
		if err == nil && rel != "" { // an update rewrites the note where it is and adds no timeline line
			n.Rel, n.AppendRel = rel, ""
		}
		return n, err
	}
	n, err := render(c)
	if err != nil {
		return err
	}
	if len(r.Redact) > 0 {
		hits, err := st.scan(n.Rel, n.Content)
		if err != nil {
			return a.scanFailed(h, err)
		}
		c = redactCopy(c, hits, r.Redact)
		if n, err = render(c); err != nil {
			return err
		}
	}
	if err := a.check(h, st, n.Rel, n.Content, n.Content, r, allowed, p); err != nil {
		return err
	}
	if a.dirtyFile(h.Name, dir, n.Rel) {
		return fmt.Errorf("%s has uncommitted changes in %s; commit or discard them first", n.Rel, dir)
	}
	p.writes = append(p.writes, pendingWrite{Hub: h.Name, Dir: dir, Rel: n.Rel, Content: n.Content})
	if n.AppendRel != "" {
		if a.dirtyFile(h.Name, dir, n.AppendRel) {
			return fmt.Errorf("%s has uncommitted changes in %s; commit or discard them first", n.AppendRel, dir)
		}
		old, _ := os.ReadFile(filepath.Join(dir, n.AppendRel))
		text := strings.TrimRight(string(old), "\n")
		if text != "" {
			text += "\n"
		}
		p.writes = append(p.writes, pendingWrite{Hub: h.Name, Dir: dir, Rel: n.AppendRel, Content: text + n.AppendLine + "\n"})
	}
	return nil
}

// check applies the deterministic scans, the origin rule and the hub's confirm setting to one file's content.
// originText is what the private-origin rule reads: the rendered file for a copy, only the added text for an edit
// of an existing note ("" when nothing new is added).
func (a *applier) check(h Hub, st scanTarget, where, content, originText string, r PlanRow, allowed map[string]string, p *rowPlan) error {
	hits, err := st.scan(where, content+"\n"+where) // the file name is scanned too (spec §6.1)
	if err != nil {
		return a.scanFailed(h, err)
	}
	var blocked []string
	for _, hit := range hits {
		if reason, ok := allowed[hit.Fingerprint]; ok {
			p.trailers[h.Name] = appendUnique(p.trailers[h.Name], "Scan-Allowed: "+hit.Fingerprint+" — "+reason)
			continue
		}
		blocked = append(blocked, fmt.Sprintf("⛔ %s %s line %d (%s) fingerprint %s", hit.Check, hit.Rule, hit.Line, hit.Excerpt, hit.Fingerprint))
	}
	if len(blocked) > 0 {
		return fmt.Errorf("%s: %s", where, strings.Join(blocked, "; "))
	}
	if h.Visibility == "team" && originText != "" {
		if copyOrigin(a.db, originText) {
			switch {
			case a.env.Review:
				return skipRow{"widens from a private hub; left for the next interactive review"}
			case !r.Confirmed:
				return fmt.Errorf("widens from a private hub into %s: needs an explicit yes for row %s", h.Name, r.Key)
			}
			p.trailers[h.Name] = appendUnique(p.trailers[h.Name], "Widened-From: private (confirmed)")
			p.widened[h.Name] = true
		}
	}
	if h.Confirm == "every-change" && !r.Confirmed && !a.env.Review {
		return fmt.Errorf("hub %s needs an explicit pick for row %s (confirm: every-change)", h.Name, r.Key)
	}
	return nil
}

// scanFailed: a scanner error refuses writes to team-visibility hubs (fail closed) and only warns for private ones.
func (a *applier) scanFailed(h Hub, err error) error {
	if h.Visibility == "team" {
		return fmt.Errorf("the scanner could not run (%v): writes to team-visibility hubs are refused", err)
	}
	a.warnings = append(a.warnings, fmt.Sprintf("hub %s: the scanner could not run (%v); written unscanned (private hub)", h.Name, err))
	return nil
}

// redactCopy replaces each redacted match in the copy's title, body and string fields with <redacted>.
func redactCopy(c PlanCopy, hits []Hit, fps []string) PlanCopy {
	want := map[string]bool{}
	for _, f := range fps {
		want[f] = true
	}
	f := map[string]any{}
	for k, v := range c.Fields {
		f[k] = v
	}
	for _, h := range hits {
		if !want[h.Fingerprint] || h.Match == "" {
			continue
		}
		c.Title = strings.ReplaceAll(c.Title, h.Match, "<redacted>")
		c.Body = strings.ReplaceAll(c.Body, h.Match, "<redacted>")
		for k, v := range f {
			if s, ok := v.(string); ok {
				f[k] = strings.ReplaceAll(s, h.Match, "<redacted>")
			}
		}
	}
	c.Fields = f
	return c
}

// dispute marks the target disputed and appends a dated ## Dispute section holding the row's one copy body.
func (a *applier) dispute(r PlanRow, target noteRef, allowed map[string]string, p *rowPlan) error {
	if len(r.Copies) != 1 || r.Copies[0].Hub != target.Hub {
		return fmt.Errorf("a dispute has one copy, for the target's hub %s", target.Hub)
	}
	text := "## Dispute\n\n" + a.env.Now.Format("2006-01-02") + ": " + strings.TrimSpace(r.Copies[0].Body)
	return a.editTarget(target, map[string]any{"status": "disputed"}, text, r.Copies[0].Body, r, allowed, p)
}

// editTarget rewrites the target note's frontmatter (and appends text), scanned like a new copy. Only the added
// text is origin-checked (the existing body may hold content widened earlier), under the row's own confirmation.
func (a *applier) editTarget(target noteRef, set map[string]any, appendText, added string, r PlanRow, allowed map[string]string, p *rowPlan) error {
	h := a.byName[target.Hub]
	if !writableHub(h) {
		return fmt.Errorf("hub %s cannot take writes (%s)", h.Name, whyNotWritable(h))
	}
	dir, err := a.checkout(h)
	if err != nil {
		return err
	}
	rel, err := a.relIn(target)
	if err != nil {
		return err
	}
	b, err := os.ReadFile(filepath.Join(dir, rel))
	if err != nil {
		return err
	}
	content, err := editNote(string(b), set, appendText)
	if err != nil {
		return fmt.Errorf("%s: %w", rel, err)
	}
	st := newScanTarget(h, a.hubs, a.extras.Block)
	confirm := r
	confirm.Confirmed = true // the target's hub already holds this note: no every-change pick needed for its edit
	if added != "" {
		confirm.Confirmed = r.Confirmed
	}
	if err := a.check(h, st, rel, content, added, confirm, allowed, p); err != nil {
		return err
	}
	if a.dirtyFile(h.Name, dir, rel) {
		return fmt.Errorf("%s has uncommitted changes in %s; commit or discard them first", rel, dir)
	}
	p.writes = append(p.writes, pendingWrite{Hub: h.Name, Dir: dir, Rel: rel, Content: content})
	return nil
}

// editNote sets frontmatter keys (keeping their order and the other keys) and appends text to the body.
func editNote(content string, set map[string]any, appendText string) (string, error) {
	if !strings.HasPrefix(content, "---\n") {
		return "", fmt.Errorf("no frontmatter")
	}
	end := strings.Index(content[4:], "\n---")
	if end < 0 {
		return "", fmt.Errorf("frontmatter is not closed")
	}
	var doc yaml.Node
	if err := yaml.Unmarshal([]byte(content[4:4+end]), &doc); err != nil {
		return "", err
	}
	m := &yaml.Node{Kind: yaml.MappingNode}
	if len(doc.Content) > 0 && doc.Content[0].Kind == yaml.MappingNode {
		m = doc.Content[0]
	}
	keys := make([]string, 0, len(set))
	for k := range set {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		var vn yaml.Node
		if err := vn.Encode(set[k]); err != nil {
			return "", err
		}
		found := false
		for i := 0; i+1 < len(m.Content); i += 2 {
			if m.Content[i].Value == k {
				m.Content[i+1], found = &vn, true
			}
		}
		if !found {
			m.Content = append(m.Content, &yaml.Node{Kind: yaml.ScalarNode, Value: k}, &vn)
		}
	}
	fm, err := yaml.Marshal(m)
	if err != nil {
		return "", err
	}
	body := strings.TrimPrefix(content[4+end+4:], "\n")
	if appendText != "" {
		body = strings.TrimRight(body, "\n") + "\n\n" + strings.TrimSpace(appendText) + "\n"
	}
	return "---\n" + string(fm) + "---\n" + body, nil
}

// writeAll writes every file to a temporary name first, then renames them all into place, so a failure while
// writing leaves none of the row behind.
func writeAll(ws []pendingWrite) error {
	var tmps []string
	cleanup := func() {
		for _, t := range tmps {
			os.Remove(t)
		}
	}
	for _, w := range ws {
		p := filepath.Join(w.Dir, w.Rel)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			cleanup()
			return err
		}
		tmp := p + ".ctx-tmp"
		if err := os.WriteFile(tmp, []byte(w.Content), 0o644); err != nil {
			cleanup()
			return err
		}
		tmps = append(tmps, tmp)
	}
	for i, w := range ws {
		if err := os.Rename(tmps[i], filepath.Join(w.Dir, w.Rel)); err != nil {
			cleanup()
			return err
		}
	}
	return nil
}

func appendUnique(l []string, s string) []string {
	for _, x := range l {
		if x == s {
			return l
		}
	}
	return append(l, s)
}

// appendLines adds lines to a session file (mode 0600), skipping lines it already holds.
func appendLines(path string, lines ...string) error {
	old, _ := os.ReadFile(path)
	have := map[string]bool{}
	for _, l := range strings.Split(string(old), "\n") {
		have[l] = true
	}
	f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	defer f.Close()
	for _, l := range lines {
		if !have[l] {
			fmt.Fprintln(f, l)
			have[l] = true
		}
	}
	return nil
}

// inManifest: rel is listed in this session's manifest for hub (ctx place apply wrote it earlier this session).
func (a *applier) inManifest(hub, rel string) bool {
	b, err := os.ReadFile(filepath.Join(a.env.PendingDir, hub+".manifest"))
	if err != nil {
		return false
	}
	for _, l := range strings.Split(string(b), "\n") {
		if f, _, _ := strings.Cut(l, "\t"); f == rel {
			return true
		}
	}
	return false
}
