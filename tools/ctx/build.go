package main

import (
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
)

// Identifiers are found by phrase matching: "RUMBA_REPORT_MARKDOWN" tokenizes to
// rumba report markdown on both the index and the query side.
const schemaSQL = `
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE hubs(name TEXT PRIMARY KEY, visibility TEXT, mode TEXT, format TEXT, fingerprint TEXT, state TEXT, last_sync TEXT,
  notes INTEGER, skipped INTEGER, description TEXT, applies_to TEXT, root TEXT, entries_hash TEXT, warning TEXT);
CREATE TABLE entries(key TEXT PRIMARY KEY, hub TEXT, id TEXT, adopted INTEGER, kind TEXT, title TEXT, summary TEXT, status TEXT,
  scope TEXT, display TEXT, date TEXT, updated TEXT, review_by TEXT, superseded_by TEXT, content_hash TEXT, applies_to TEXT,
  labels TEXT, body TEXT, sources TEXT, path TEXT, visibility TEXT, stale_days INTEGER, copy TEXT,
  author TEXT, edited_by TEXT, hidden TEXT, copy_body TEXT);
CREATE INDEX entries_id ON entries(id);
CREATE INDEX entries_path ON entries(path);
CREATE TABLE sections(id INTEGER PRIMARY KEY, entry_key TEXT, heading TEXT, text TEXT);
CREATE INDEX sections_entry ON sections(entry_key);
CREATE TABLE links(src TEXT, dst TEXT, type TEXT);
CREATE TABLE howto(source TEXT PRIMARY KEY, content TEXT);
CREATE VIRTUAL TABLE fts USING fts5(title, summary, headings, body, tokenize="porter unicode61");
INSERT INTO fts(fts, rank) VALUES('rank', 'bm25(10.0, 5.0, 3.0, 1.0)');`

type section struct{ heading, text string }

// splitSections turns a markdown body into (heading, text) pairs; text before the first heading has heading "".
func splitSections(body string) []section {
	var out []section
	cur := section{}
	for _, line := range strings.Split(body, "\n") {
		if strings.HasPrefix(line, "#") {
			if strings.TrimSpace(cur.text) != "" || cur.heading != "" {
				out = append(out, cur)
			}
			cur = section{heading: strings.TrimSpace(strings.TrimLeft(line, "#"))}
			continue
		}
		cur.text += line + "\n"
	}
	if strings.TrimSpace(cur.text) != "" || cur.heading != "" {
		out = append(out, cur)
	}
	return out
}

// hubState is one hub as the combined index records it.
type hubState struct {
	Hub         Hub
	Result      readResult
	Fingerprint string
	State       string // ok, offline, auth, host-key, no-branch, dirty, diverged, other-branch, missing, pending, not-a-clone, format-error, query
	LastSync    string // RFC3339 time of the last successful fetch ("" for path hubs)
}

func nonNilList(v []string) []string {
	if v == nil {
		return []string{}
	}
	return v
}

// notesHash fingerprints a hub's active and disputed notes by key, status and content, so the mod can tell
// a change in content from a rebuild.
func notesHash(notes []Note) string {
	var lines []string
	for _, n := range notes {
		if n.Status == "active" || n.Status == "disputed" {
			lines = append(lines, n.Key()+" "+n.Status+" "+n.ContentHash)
		}
	}
	sort.Strings(lines)
	sum := sha256.Sum256([]byte(strings.Join(lines, "\n")))
	return hex.EncodeToString(sum[:])[:16]
}

func insertNote(tx *sql.Tx, n Note, visibility string) error {
	at, _ := json.Marshal(nonNilList(n.AppliesTo))
	labels := n.Labels
	if labels == nil {
		labels = map[string][]string{}
	}
	lb, _ := json.Marshal(labels)
	srcs, _ := json.Marshal(nonNilList(n.Sources))
	var sb any
	if n.SupersededBy != "" {
		sb = n.SupersededBy
	}
	status := n.Status
	if status == "" {
		status = "active"
	}
	key := n.Key()
	if _, err := tx.Exec(`INSERT INTO entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`,
		key, n.Hub, n.ID, n.Adopted, n.Kind, n.Title, n.Summary, status, n.Scope, n.Display, n.Date, n.Updated,
		n.ReviewBy, sb, n.ContentHash, string(at), string(lb), n.Body, string(srcs), n.Path, visibility, n.StaleDays, n.Copy,
		n.Author, n.EditedBy, n.Hidden, n.copyBody); err != nil {
		return err
	}
	// One entry-level row (summary) plus one row per heading, so a document-level match always exists.
	secs := append([]section{{heading: "", text: n.Summary}}, splitSections(n.Body)...)
	var headings []string
	for _, s := range secs {
		if s.heading != "" {
			headings = append(headings, s.heading)
		}
	}
	for _, s := range secs {
		res, err := tx.Exec(`INSERT INTO sections(entry_key, heading, text) VALUES(?,?,?)`, key, s.heading, s.text)
		if err != nil {
			return err
		}
		rowid, _ := res.LastInsertId()
		if _, err := tx.Exec(`INSERT INTO fts(rowid, title, summary, headings, body) VALUES(?,?,?,?,?)`,
			rowid, n.Title, n.Summary, strings.Join(headings, " "), n.Title+" › "+s.heading+"\n"+s.text); err != nil {
			return err
		}
	}
	for _, l := range n.Links {
		if _, err := tx.Exec(`INSERT INTO links VALUES(?,?,?)`, l.Src, l.Dst, l.Type); err != nil {
			return err
		}
	}
	return nil
}

// writeIndex builds dir/index.db and dir/manifest.json from the hubs' notes. Team-visibility hubs are written
// first, so their declared sources and howtos win a name clash. The build id hashes the hubs' fingerprints and
// states, so an unchanged corpus keeps its id.
func writeIndex(dir string, states []hubState) (*Manifest, error) {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, err
	}
	states = append([]hubState{}, states...)
	sort.SliceStable(states, func(i, j int) bool {
		ti, tj := states[i].Hub.Visibility == "team", states[j].Hub.Visibility == "team"
		if ti != tj {
			return ti
		}
		return states[i].Hub.Name < states[j].Hub.Name
	})
	out := filepath.Join(dir, "index.db")
	_ = os.Remove(out)
	db, err := sql.Open("sqlite", "file:"+out+"?_pragma=journal_mode(DELETE)")
	if err != nil {
		return nil, err
	}
	defer db.Close()
	if _, err := db.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("schema: %w", err)
	}
	tx, err := db.Begin()
	if err != nil {
		return nil, err
	}
	defer tx.Rollback()
	fp := sha256.New()
	total := 0
	keys := map[string]bool{}
	for _, s := range states {
		h := s.Hub
		fmt.Fprintf(fp, "%s %s %s\n", h.Name, s.Fingerprint, s.State)
		// A key seen before (a reader that let a duplicate through) is skipped, never a failed build.
		var notes []Note
		skipped := len(s.Result.Skipped)
		for _, n := range s.Result.Notes {
			n = markHidden(n)
			if keys[n.Key()] {
				skipped++
				continue
			}
			keys[n.Key()] = true
			notes = append(notes, n)
		}
		at, _ := json.Marshal(nonNilList(s.Result.Extras.AppliesTo))
		if _, err := tx.Exec(`INSERT INTO hubs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)`, h.Name, h.Visibility, h.Mode, h.Format,
			s.Fingerprint, s.State, s.LastSync, len(notes), skipped, withoutHidden(s.Result.Extras.Description),
			withoutHidden(string(at)), h.Root(), notesHash(notes), s.Result.Warning); err != nil {
			return nil, err
		}
		if text := withoutHidden(s.Result.Extras.SourcesYAML); text != "" {
			var probe map[string]any
			if err := yaml.Unmarshal([]byte(text), &probe); err != nil {
				return nil, fmt.Errorf("hub %s sources.yaml: %w", h.Name, err)
			}
			if _, err := tx.Exec(`INSERT INTO meta VALUES(?,?)`, "sources_yaml:"+h.Name, text); err != nil {
				return nil, err
			}
		}
		names := make([]string, 0, len(s.Result.Extras.Howtos))
		for n := range s.Result.Extras.Howtos {
			names = append(names, n)
		}
		sort.Strings(names)
		for _, n := range names {
			if _, err := tx.Exec(`INSERT OR IGNORE INTO howto VALUES(?,?)`, n, withoutHidden(s.Result.Extras.Howtos[n])); err != nil {
				return nil, err
			}
		}
		for _, n := range notes {
			if err := insertNote(tx, n, h.Visibility); err != nil {
				return nil, fmt.Errorf("hub %s note %s: %w", h.Name, n.Key(), err)
			}
		}
		total += len(notes)
	}
	buildID := hex.EncodeToString(fp.Sum(nil))[:16]
	if _, err := tx.Exec(`INSERT INTO meta VALUES('build_id',?),('corpus_sha',?)`, buildID, buildID); err != nil {
		return nil, err
	}
	if err := tx.Commit(); err != nil {
		return nil, err
	}
	if _, err := db.Exec(`VACUUM`); err != nil {
		return nil, err
	}
	if err := db.Close(); err != nil {
		return nil, err
	}
	hash, err := fileSHA256(out)
	if err != nil {
		return nil, err
	}
	st, err := os.Stat(out)
	if err != nil {
		return nil, err
	}
	m := Manifest{BuildID: buildID, CorpusSHA: buildID, BuiltAt: time.Now().UTC().Format(time.RFC3339),
		Shards: []Shard{{Collection: "hubs", ContentHash: hash, Bytes: st.Size(), DocCount: total}}}
	mb, _ := json.MarshalIndent(m, "", "  ")
	return &m, os.WriteFile(filepath.Join(dir, "manifest.json"), append(mb, '\n'), 0o644)
}
