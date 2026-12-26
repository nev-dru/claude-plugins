package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

// saveConfig writes the config file a person keeps by hand. ctx itself only reads it.
func saveConfig(c config) error {
	if err := os.MkdirAll(filepath.Dir(configPath()), 0o755); err != nil {
		return err
	}
	b, _ := json.MarshalIndent(c, "", "  ")
	return os.WriteFile(configPath(), append(b, '\n'), 0o644)
}

// fixtureEntry is one entry of the catalog-shaped JSON the tests have always used (catalogJSON).
type fixtureEntry struct {
	ID           string              `json:"id"`
	Kind         string              `json:"kind"`
	Title        string              `json:"title"`
	Summary      string              `json:"summary"`
	Status       string              `json:"status"`
	Scope        string              `json:"scope"`
	Date         string              `json:"date"`
	Updated      string              `json:"updated"`
	ReviewBy     string              `json:"review_by"`
	SupersededBy *string             `json:"superseded_by"`
	ContentHash  string              `json:"content_hash"`
	AppliesTo    []string            `json:"applies_to"`
	Labels       map[string][]string `json:"labels"`
	Body         string              `json:"body"`
}

// notesFromCatalog turns catalog-shaped JSON into hub notes, as readAgentHub would produce them.
func notesFromCatalog(t *testing.T, hub, text string) []Note {
	t.Helper()
	var cat struct {
		Entries []fixtureEntry `json:"entries"`
		Links   []Link         `json:"links"`
	}
	if err := json.Unmarshal([]byte(text), &cat); err != nil {
		t.Fatal(err)
	}
	var notes []Note
	for _, e := range cat.Entries {
		n := Note{Hub: hub, ID: e.ID, Kind: e.Kind, Title: e.Title, Summary: e.Summary, Status: e.Status, Scope: e.Scope,
			Date: e.Date, Updated: e.Updated, ReviewBy: e.ReviewBy, ContentHash: e.ContentHash, AppliesTo: e.AppliesTo,
			Labels: e.Labels, Body: e.Body, StaleDays: 365}
		if n.Date == "" {
			n.Date = e.Updated
		}
		if e.SupersededBy != nil {
			n.SupersededBy = noteKey(hub, *e.SupersededBy, false)
		}
		for _, l := range cat.Links {
			if l.Src == e.ID {
				n.Links = append(n.Links, Link{Src: noteKey(hub, l.Src, false), Dst: noteKey(hub, l.Dst, false), Type: l.Type})
			}
		}
		notes = append(notes, n)
	}
	return notes
}

const fixtureSources = "kb: {description: Reviewed team knowledge, kind: index, default: true}\njira: {description: Issues, kind: declared, query: native, howto: howto/jira.md, default: false}\n"

// buildFixture writes an index holding the team hub (catalogJSON) plus any extra hubs, and returns the
// index and manifest paths.
func buildFixture(t *testing.T, extra ...hubState) (string, string) {
	t.Helper()
	dir := t.TempDir()
	team := hubState{Hub: Hub{Name: "team", Visibility: "team", Mode: "editable", Format: "builtin:ctx-agent"},
		Result: readResult{Notes: notesFromCatalog(t, "team", catalogJSON),
			Extras: hubExtras{SourcesYAML: fixtureSources, Howtos: map[string]string{"jira": "JQL: project = X\n"}}},
		Fingerprint: "fp-team", State: "ok"}
	if _, err := writeIndex(dir, append([]hubState{team}, extra...)); err != nil {
		t.Fatal(err)
	}
	return filepath.Join(dir, "index.db"), filepath.Join(dir, "manifest.json")
}

// privateHub is a private hub state for tests; notes get the hub name, active status and the hub as scope.
func privateHub(name string, notes ...Note) hubState {
	for i := range notes {
		notes[i].Hub = name
		if notes[i].Status == "" {
			notes[i].Status = "active"
		}
		if notes[i].Scope == "" {
			notes[i].Scope = name
		}
	}
	return hubState{Hub: Hub{Name: name, Visibility: "private", Mode: "editable", Format: "plain"},
		Result: readResult{Notes: notes}, Fingerprint: "fp-" + name, State: "ok"}
}
