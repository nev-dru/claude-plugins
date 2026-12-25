package main

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
)

var sessionNameRe = regexp.MustCompile(`^[A-Za-z0-9._-]{1,80}$`)

// placeSession names this session's folder (hub routing spec §4.4): the Claude Code session, or "manual"
// outside one (each shell command starts fresh, so a generated id could not reach the next command).
func placeSession() string {
	if s := sessionID(); s != "" && sessionNameRe.MatchString(s) && !strings.Contains(s, "..") {
		return s
	}
	return "manual"
}

// pendingDir is ~/.config/ctx/pending/<session>, mode 0700: it holds raw text, secrets included, until cleanup.
func pendingDir(session string) (string, error) {
	d := filepath.Join(localCtxDir(), "pending", session)
	if err := os.MkdirAll(d, 0o700); err != nil {
		return "", err
	}
	return d, os.Chmod(d, 0o700)
}

// PlaceItem is one candidate the model wants filed (hub routing spec §5.1).
type PlaceItem struct {
	Key    string   `json:"key"`
	Layer  string   `json:"layer"` // personal | team | project (intake's answer)
	Title  string   `json:"title"`
	Text   string   `json:"text"`
	Refs   []string `json:"refs,omitempty"`
	Origin string   `json:"origin,omitempty"`
}

type similarNote struct {
	Key   string  `json:"key"`
	Title string  `json:"title"`
	Score float64 `json:"score"`
}

type candidate struct {
	Hub             string        `json:"hub"`
	AppliesTo       []string      `json:"applies_to,omitempty"`
	Similar         []similarNote `json:"similar,omitempty"`
	CwdInside       bool          `json:"cwd_inside,omitempty"`
	ReadThisSession bool          `json:"read_this_session,omitempty"`
	Widens          bool          `json:"widens,omitempty"`
	Confirm         string        `json:"confirm"`
	Belongs         string        `json:"belongs,omitempty"`
	Scan            []Hit         `json:"scan,omitempty"`
	ScanError       string        `json:"scan_error,omitempty"`
}

type itemSignals struct {
	Key        string      `json:"key"`
	Candidates []candidate `json:"candidates"`
	GuessPool  []string    `json:"guess_pool"`
	Fallback   string      `json:"fallback,omitempty"`
	Origin     string      `json:"origin"`
}

type signalsOut struct {
	Session    string        `json:"session"`
	DefaultHub string        `json:"default_hub,omitempty"`
	Warnings   []string      `json:"warnings,omitempty"`
	Items      []itemSignals `json:"items"`
}

type placeEnv struct {
	Cwd, Repo, Session string
	TeamOnly           bool
}

// refMatches: an item ref matches a hub's applies_to entry exactly or by * glob (jira:ORB-* matches jira:ORB-412).
func refMatches(ref, pattern string) bool {
	ok, _ := path.Match(pattern, ref)
	return ok
}

// builtinBelongs points the model at intake.md for hubs whose format has no HUB.md (the skill reads it).
var builtinBelongs = map[string]string{"builtin:ctx-agent": "intake.md: L3 — Team hub", "builtin:ctx-personal": "intake.md: Personal layer"}

// itemOrigin: the item is private when its text copies a private note, or when the model names a private note
// as its source.
func itemOrigin(db *sql.DB, hubs []Hub, it PlaceItem) (bool, string) {
	if _, key, ok := privateOrigin(db, it.Title+"\n"+it.Text); ok {
		return true, key
	}
	if i := strings.IndexAny(it.Origin, "/:"); i > 0 {
		for _, h := range hubs {
			if h.Name == it.Origin[:i] && h.Visibility != "team" {
				return true, it.Origin
			}
		}
	}
	return false, ""
}

// sessionHubs are the hubs this session searched or read, from the usage log.
func sessionHubs(session string, hubs []Hub) map[string]bool {
	out := map[string]bool{}
	if session == "" || session == "manual" {
		return out
	}
	names := map[string]bool{}
	for _, h := range hubs {
		names[h.Name] = true
	}
	add := func(ref string) {
		if i := strings.IndexAny(ref, "/:"); i > 0 && names[ref[:i]] {
			out[ref[:i]] = true
		}
	}
	lines, _ := readLog(false, session)
	for _, l := range lines {
		var rec map[string]any
		if json.Unmarshal([]byte(l), &rec) != nil {
			continue
		}
		switch rec["cmd"] {
		case "search":
			for _, k := range stringList(rec["results"]) {
				add(k)
			}
		case "get":
			add(str(rec["id"]))
		}
	}
	return out
}

func firstWords(s string, n int) string {
	f := strings.Fields(s)
	if len(f) > n {
		f = f[:n]
	}
	return strings.Join(f, " ")
}

// placeSignals gathers, per item and per writable hub, the facts the model picks hubs from (hub routing spec
// §5.1). It writes nothing. In team-only runs the only candidate is the main team hub and a private origin is
// reported as "private", so nothing private reaches the unattended run.
func placeSignals(db *sql.DB, hubs []Hub, extras registryExtras, items []PlaceItem, env placeEnv) (signalsOut, error) {
	if len(items) == 0 {
		return signalsOut{}, fmt.Errorf("no items: write one object per candidate (key, layer, title, text)")
	}
	out := signalsOut{Session: env.Session}
	def, warn := defaultHub(hubs, extras.DefaultHub)
	main := mainTeamHub(hubs)
	if warn != "" && !env.TeamOnly {
		out.Warnings = append(out.Warnings, warn)
	}
	if !env.TeamOnly {
		out.DefaultHub = def
	}
	coverage := map[string][]string{}
	if rows, err := db.Query(`SELECT name, COALESCE(applies_to,'[]') FROM hubs`); err == nil {
		for rows.Next() {
			var n, at string
			if rows.Scan(&n, &at) == nil {
				var refs []string
				json.Unmarshal([]byte(at), &refs)
				coverage[n] = refs
			}
		}
		rows.Close()
	}
	read := sessionHubs(env.Session, hubs)
	for _, it := range items {
		if it.Key == "" || strings.TrimSpace(it.Title) == "" {
			return signalsOut{}, fmt.Errorf("item %+v: key and title are required", it)
		}
		if it.Layer != "personal" && it.Layer != "team" && it.Layer != "project" {
			return signalsOut{}, fmt.Errorf("item %s: layer must be personal, team or project, got %q", it.Key, it.Layer)
		}
		priv, originKey := itemOrigin(db, hubs, it)
		s := itemSignals{Key: it.Key, Origin: it.Origin, Candidates: []candidate{}, GuessPool: []string{}}
		switch {
		case priv && env.TeamOnly:
			s.Origin = "private"
		case priv:
			s.Origin = originKey
		case s.Origin == "":
			s.Origin = "conversation"
		}
		for _, h := range hubs {
			if !writableHub(h) || env.TeamOnly && h.Name != main {
				continue
			}
			c := candidate{Hub: h.Name, Confirm: h.Confirm, Widens: priv && h.Visibility == "team", Belongs: builtinBelongs[h.Format]}
			if spec := hubSpecQuiet(h); spec != nil {
				c.Belongs = spec.belongs()
			}
			for _, pat := range coverage[h.Name] {
				for _, ref := range it.Refs {
					if refMatches(ref, pat) {
						c.AppliesTo = append(c.AppliesTo, ref+" matches "+pat)
					}
				}
				if env.Repo != "" && pat == "repo:"+env.Repo {
					c.AppliesTo = append(c.AppliesTo, "repo:"+env.Repo+" is the cwd repo")
				}
			}
			if cards, err := search(db, searchOpts{Query: it.Title + " " + firstWords(it.Text, 30), Limit: 3, Scope: scope{Hubs: []string{h.Name}, TeamOnly: env.TeamOnly}}); err == nil {
				for _, cd := range cards {
					c.Similar = append(c.Similar, similarNote{Key: cd.Key, Title: cd.Title, Score: float64(int(-cd.Score*100)) / 100})
				}
			}
			if root := h.Root(); root != "" && env.Cwd != "" && (env.Cwd == root || strings.HasPrefix(env.Cwd, root+string(filepath.Separator))) {
				c.CwdInside = true
			}
			c.ReadThisSession = read[h.Name]
			if hits, err := newScanTarget(h, hubs, extras.Block).scan("item "+it.Key, it.Title+"\n"+it.Text); err != nil {
				c.ScanError = err.Error()
			} else {
				c.Scan = hits
			}
			s.Candidates = append(s.Candidates, c)
			if it.Layer == "personal" && h.Visibility != "team" || it.Layer != "personal" && h.Visibility == "team" {
				s.GuessPool = append(s.GuessPool, h.Name)
			}
		}
		sort.Strings(s.GuessPool)
		switch it.Layer {
		case "personal":
			if !env.TeamOnly {
				s.Fallback = def
			}
		case "team":
			s.Fallback = main
		}
		out.Items = append(out.Items, s)
	}
	return out, nil
}
