package main

import (
	"testing"
)

const catalogJSON = `{"corpus_sha":"abc1234","entries":[
 {"id":"01J9ZK3Q7R8M2V5X1B4N6D8F0A","kind":"gotcha","title":"Billing retries are not idempotent","summary":"Retrying POST /charges can double-charge. Always pass Idempotency-Key.","status":"active","scope":"payments-api","collection":"hub/payments-api/hot","date":"2026-09-14","updated":"2026-09-14","review_by":"2027-03-13","superseded_by":null,"content_hash":"h1","applies_to":["component:payments-api","path:rumbaw//src/pay/**"],"labels":{"domain":["payments"]},"body":"## Why\nRUMBA_REPORT_MARKDOWN is read in docs/ci.md.\n\n## Do\nPass the key.\n"},
 {"id":"01J9ZK3Q7R8M2V5X1B4N6D8F0B","kind":"decision","title":"Old retry rule","summary":"Historical rule about retries that was superseded by the idempotency entry.","status":"deprecated","scope":"payments-api","collection":"hub/payments-api/cold","date":"","updated":"2026-01-01","review_by":"2027-01-01","superseded_by":"01J9ZK3Q7R8M2V5X1B4N6D8F0A","content_hash":"h2","applies_to":["repo:rumbaw"],"labels":{},"body":"## Why\nold\n"},
 {"id":"01J9ZK3Q7R8M2V5X1B4N6D8F0C","kind":"convention","title":"Retries use exponential backoff","summary":"Retries back off exponentially; contested by the payments team who want fixed delays.","status":"disputed","scope":"payments-api","collection":"hub/payments-api/hot","date":"2026-09-20","updated":"2026-09-20","review_by":"2027-03-19","superseded_by":null,"content_hash":"h3","applies_to":["repo:rumbaw"],"labels":{},"body":"## Why\ncontested\n"},
 {"id":"01J9ZK3Q7R8M2V5X1B4N6D8F0D","kind":"convention","title":"Logs are JSON lines","summary":"Every service writes structured JSON log lines; plain text logging is rejected in review.","status":"active","scope":"rumbaw","collection":"hub/rumbaw/hot","date":"2026-09-21","updated":"2026-09-21","review_by":"2027-09-21","superseded_by":null,"content_hash":"h4","applies_to":["repo:rumbaw"],"labels":{},"body":"## Do\nUse the json logger.\n"}],
 "links":[{"src":"01J9ZK3Q7R8M2V5X1B4N6D8F0A","dst":"01J9ZK3Q7R8M2V5X1B4N6D8F0B","type":"supersedes"}]}`

func TestBuildWritesEntriesSectionsAndFTS(t *testing.T) {
	out, _ := buildFixture(t)
	db, err := OpenIndex(out)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var n int
	db.QueryRow(`SELECT count(*) FROM entries`).Scan(&n)
	if n != 4 {
		t.Fatalf("entries = %d, want 4", n)
	}
	db.QueryRow(`SELECT count(*) FROM sections WHERE entry_key='team/01J9ZK3Q7R8M2V5X1B4N6D8F0A'`).Scan(&n)
	if n != 3 {
		t.Fatalf("sections for A = %d, want 3 (entry row + Why + Do)", n)
	}
	db.QueryRow(`SELECT count(*) FROM fts WHERE fts MATCH '"RUMBA_REPORT_MARKDOWN"'`).Scan(&n)
	if n != 1 {
		t.Fatalf("identifier phrase match = %d, want 1", n)
	}
	db.QueryRow(`SELECT count(*) FROM fts WHERE fts MATCH '"docs/ci.md"'`).Scan(&n)
	if n != 1 {
		t.Fatalf("path phrase match = %d, want 1", n)
	}
	db.QueryRow(`SELECT count(*) FROM fts WHERE fts MATCH '"REPORT_MARKDOWN"'`).Scan(&n)
	if n != 1 {
		t.Fatalf("partial identifier phrase match = %d, want 1", n)
	}
	var v string
	db.QueryRow(`SELECT date FROM entries WHERE id='01J9ZK3Q7R8M2V5X1B4N6D8F0B'`).Scan(&v)
	if v != "2026-01-01" {
		t.Fatalf("an entry without an authored date should carry its updated date, got %q", v)
	}
	db.QueryRow(`SELECT notes FROM hubs WHERE name='team'`).Scan(&n)
	if n != 4 {
		t.Fatalf("hubs row: notes = %d, want 4", n)
	}
	db.QueryRow(`SELECT content FROM howto WHERE source='jira'`).Scan(&v)
	if v == "" {
		t.Fatal("howto jira missing")
	}
}

func TestManifestHashMatchesFile(t *testing.T) {
	out, manifest := buildFixture(t)
	m, err := readManifest(manifest)
	if err != nil {
		t.Fatal(err)
	}
	got, err := fileSHA256(out)
	if err != nil {
		t.Fatal(err)
	}
	if m.Shards[0].ContentHash != got {
		t.Fatalf("manifest hash %s != file %s", m.Shards[0].ContentHash, got)
	}
	if m.Shards[0].DocCount != 4 {
		t.Fatalf("doc_count %d", m.Shards[0].DocCount)
	}
}
