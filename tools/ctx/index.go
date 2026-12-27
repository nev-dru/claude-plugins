package main

import (
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"

	_ "modernc.org/sqlite"
)

type Shard struct {
	Collection  string `json:"collection"`
	ContentHash string `json:"content_hash"`
	Bytes       int64  `json:"bytes"`
	DocCount    int    `json:"doc_count"`
}

type Manifest struct {
	BuildID   string  `json:"build_id"`
	CorpusSHA string  `json:"corpus_sha"`
	BuiltAt   string  `json:"built_at"`
	Shards    []Shard `json:"shards"`
}

func readManifest(path string) (*Manifest, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var m Manifest
	return &m, json.Unmarshal(b, &m)
}

func fileSHA256(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

// OpenIndex opens an index read-only. The builder is the only writer.
func OpenIndex(path string) (*sql.DB, error) {
	if _, err := os.Stat(path); err != nil {
		return nil, fmt.Errorf("index not found at %s (run `ctx sync`)", path)
	}
	return sql.Open("sqlite", "file:"+path+"?mode=ro&immutable=1")
}

// openVerified refuses an index whose sha256 differs from its manifest.
func openVerified(indexPath, manifestPath string) (*sql.DB, *Manifest, error) {
	m, err := readManifest(manifestPath)
	if err != nil {
		return nil, nil, err
	}
	got, err := fileSHA256(indexPath)
	if err != nil {
		return nil, nil, err
	}
	if len(m.Shards) == 0 || m.Shards[0].ContentHash != got {
		want := "(none)"
		if len(m.Shards) > 0 {
			want = m.Shards[0].ContentHash
		}
		return nil, nil, fmt.Errorf("index refused: manifest hash %s, file hash %s (run `ctx sync`)", want, got)
	}
	db, err := OpenIndex(indexPath)
	return db, m, err
}

// currentIndex says whether db has the columns this ctx reads. A session on another plugin version may have
// installed the index, and a new ctx starts on the index its older version left.
func currentIndex(db *sql.DB) bool {
	rows, err := db.Query(`SELECT author, edited_by, hidden, copy_body FROM entries LIMIT 0`)
	if err != nil {
		return false
	}
	rows.Close()
	return true
}

// dbHandle wraps *sql.DB so main can defer Close on a nil-safe value.
type dbHandle struct{ *sql.DB }

func (h dbHandle) Close() {
	if h.DB != nil {
		h.DB.Close()
	}
}
