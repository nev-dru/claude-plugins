package main

import (
	"path/filepath"
	"testing"
)

func TestBodyHashIgnoresWhitespace(t *testing.T) {
	a := bodyHash("Retry 7 times.\r\nCap at 90 s.\n")
	if len(a) != 8 {
		t.Fatalf("want 8 hex chars, got %q", a)
	}
	if a != bodyHash("  Retry 7 times.\nCap at   90 s.") {
		t.Fatal("line endings and wrapping must not change the hash")
	}
	if a == bodyHash("Retry 8 times.\nCap at 90 s.") {
		t.Fatal("a word change must change the hash")
	}
}

func TestParseCopyStamp(t *testing.T) {
	s := copyStamp("01M4C2ABCDEFGHJKMNPQRSTVWX", "body")
	gen, hash, ok := parseCopyStamp(s)
	if !ok || gen != "01M4C2ABCDEFGHJKMNPQRSTVWX" || hash != bodyHash("body") {
		t.Fatalf("%q → %q %q %v", s, gen, hash, ok)
	}
	for _, bad := range []string{"", "x:y", "01M4C2ABCDEFGHJKMNPQRSTVWX:XYZ", "01M4C2ABCDEFGHJKMNPQRSTVWX:3f2a9c1"} {
		if _, _, ok := parseCopyStamp(bad); ok {
			t.Errorf("%q parsed", bad)
		}
	}
}

func TestReadersKeepIdsAndCopyStamps(t *testing.T) {
	stamp := copyStamp("01M4C2ABCDEFGHJKMNPQRSTVWX", "Body.\n")
	plain := t.TempDir()
	writeFile(t, filepath.Join(plain, "notes", "a.md"), "---\nid: 01M4B9ABCDEFGHJKMNPQRSTVWX\ntitle: A\ncopy: "+stamp+"\n---\nBody.\n")
	r := readMarkdownHub(Hub{Name: "vault", Path: plain}, nil)
	if len(r.Notes) != 1 || r.Notes[0].Key() != "vault/01M4B9ABCDEFGHJKMNPQRSTVWX" || r.Notes[0].Copy != stamp {
		t.Fatalf("a plain hub keeps a frontmatter id and the copy stamp: %+v", r.Notes)
	}
	team := t.TempDir()
	writeFile(t, filepath.Join(team, "entries", "01M4B9ABCDEFGHJKMNPQRSTVWX.md"),
		"---\nschema: kb/v1\nid: 01M4B9ABCDEFGHJKMNPQRSTVWX\nkind: decision\ntitle: A\nsummary: s\nstatus: active\ncopy: "+stamp+"\n---\nBody.\n")
	if r := readAgentHub(Hub{Name: "team", Path: team}); len(r.Notes) != 1 || r.Notes[0].Copy != stamp {
		t.Fatalf("team reader: %+v", r.Notes)
	}
	personal := t.TempDir()
	writeFile(t, filepath.Join(personal, "entries", "01M4B9ABCDEFGHJKMNPQRSTVWX.md"),
		"---\nid: 01M4B9ABCDEFGHJKMNPQRSTVWX\nkind: fact\ntitle: A\ncopy: "+stamp+"\n---\nBody.\n")
	if r := readPersonalHub(Hub{Name: "personal", Path: personal}); len(r.Notes) != 1 || r.Notes[0].Copy != stamp {
		t.Fatalf("personal reader: %+v", r.Notes)
	}
}

func TestHubSpecBlockAndBelongs(t *testing.T) {
	s, err := parseHubSpec("---\nhub: orbit\nblock: ['(?i)project falcon']\n---\n# Orbit\n\n## What belongs here\n- Orbit decisions (ORB-*)\n- Not here: Go advice\n\n## Filing rules\n- One per file\n")
	if err != nil {
		t.Fatal(err)
	}
	if len(s.Block) != 1 || s.Block[0] != "(?i)project falcon" {
		t.Fatalf("block %v", s.Block)
	}
	if got := s.belongs(); got != "- Orbit decisions (ORB-*)\n- Not here: Go advice" {
		t.Fatalf("belongs %q", got)
	}
	var none *HubSpec
	if none.belongs() != "" {
		t.Fatal("nil spec")
	}
}

func TestCacheFromOlderReaderIsIgnored(t *testing.T) {
	syncHome(t)
	writeFile(t, cachePath("vault"), `{"fingerprint":"fp","result":{"notes":[]}}`)
	if loadCache("vault") != nil {
		t.Fatal("a cache written by an older reader must be re-read")
	}
	saveCache("vault", notesCache{Fingerprint: "fp"})
	if c := loadCache("vault"); c == nil || c.Reader != readerVersion {
		t.Fatalf("%+v", c)
	}
}

func TestIndexStoresCopyStamp(t *testing.T) {
	stamp := copyStamp("01M4C2ABCDEFGHJKMNPQRSTVWX", "b")
	idx, _ := buildFixture(t, privateHub("vault", Note{ID: "01M4B9ABCDEFGHJKMNPQRSTVWX", Kind: "note", Title: "A", Body: "b", Copy: stamp}))
	db, err := OpenIndex(idx)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var got string
	if err := db.QueryRow(`SELECT copy FROM entries WHERE key='vault/01M4B9ABCDEFGHJKMNPQRSTVWX'`).Scan(&got); err != nil || got != stamp {
		t.Fatalf("copy column: %q %v", got, err)
	}
}
