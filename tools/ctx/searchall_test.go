// ctx/searchall_test.go
package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// TestHelperQueryHub is not a test: the query-hub tests run this test binary as a hub's command.
func TestHelperQueryHub(t *testing.T) {
	mode := os.Getenv("CTX_HELPER_QUERY")
	if mode == "" {
		return
	}
	args := os.Args
	for i, a := range args {
		if a == "--" {
			args = args[i+1:]
			break
		}
	}
	switch mode {
	case "echo":
		b, _ := json.Marshal([]map[string]any{{"id": "r1", "title": "args", "text": strings.Join(args, "|")}})
		os.Stdout.Write(b)
	case "sleep":
		time.Sleep(10 * time.Second)
	case "fail":
		fmt.Fprintln(os.Stderr, "no such index")
		os.Exit(3)
	case "garbage":
		fmt.Print("warning: model missing\n[{")
	case "huge":
		os.Stdout.Write([]byte(strings.Repeat("x", 2<<20)))
	}
	os.Exit(0)
}

func helperHub(t *testing.T, mode string) Hub {
	t.Setenv("CTX_HELPER_QUERY", mode)
	return Hub{Name: "my-data", Format: "query", Visibility: "private", Timeout: "1s",
		Query: os.Args[0] + " -test.run=TestHelperQueryHub -- {q}",
		Get:   os.Args[0] + " -test.run=TestHelperQueryHub -- {id}",
		Map:   map[string]string{"id": "id", "title": "title", "summary": "text"}}
}

func TestQueryHubArgsAreNotInterpolated(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	h := helperHub(t, "echo")
	q := `it's "quoted" --flag $(rm -rf ~) ; ls`
	hits, err := runQuery(h, h.Query, "{q}", q)
	if err != nil || len(hits) != 1 {
		t.Fatalf("%v %+v", err, hits)
	}
	if hits[0].Text != q || hits[0].Card.Key != "my-data/r1" {
		t.Fatalf("the query must arrive as one argument: %q (%s)", hits[0].Text, hits[0].Card.Key)
	}
	if _, err := queryArgs("tool --q={q}", "{q}", "x"); err == nil {
		t.Fatal("a placeholder inside a word must be refused")
	}
	if _, err := runQuery(h, h.Get, "{id}", "../x y"); err == nil {
		t.Fatal("an id with a space must be refused")
	}
	if w, _ := splitWords(`vex --db "~/a b.db" search`); len(w) != 4 || w[2] != "~/a b.db" {
		t.Fatalf("quotes group words: %q", w)
	}
}

func TestQueryHubFailuresAreSkipped(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	for _, mode := range []string{"sleep", "fail", "garbage"} {
		h := helperHub(t, mode)
		start := time.Now()
		cards, notes, err := searchAll(db, []Hub{h}, searchOpts{Query: "retries", Limit: 10})
		if err != nil || len(cards) == 0 || cards[0].Hub != "team" {
			t.Fatalf("%s: the team's results still come back: %v %+v", mode, err, cards)
		}
		if len(notes) != 1 || !strings.HasPrefix(notes[0], "my-data: ") {
			t.Fatalf("%s: notes %v", mode, notes)
		}
		if time.Since(start) > 3*time.Second {
			t.Fatalf("%s: waited %v", mode, time.Since(start))
		}
		if st, _ := readQueryState("my-data"); st != "error" {
			t.Fatalf("%s: failure not recorded", mode)
		}
	}
	searchAll(db, []Hub{helperHub(t, "echo")}, searchOpts{Query: "retries", Limit: 10})
	if st, _ := readQueryState("my-data"); st != "" {
		t.Fatal("a success clears the error")
	}
}

func TestQueryHubOutputIsCapped(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	h := helperHub(t, "huge")
	if _, err := runQuery(h, h.Query, "{q}", "x"); err == nil || !strings.Contains(err.Error(), "over") {
		t.Fatalf("huge output: %v", err)
	}
}

func TestQueryHubGet(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	h := helperHub(t, "echo")
	s, err := getFromQueryHub([]Hub{h}, "my-data/r1", false)
	if err != nil || !strings.Contains(s, "[my-data/r1] args") || !strings.Contains(s, "r1") {
		t.Fatalf("get: %v\n%s", err, s)
	}
	if _, err := getFromQueryHub([]Hub{h}, "my-data/r1", true); err == nil {
		t.Fatal("a private query hub is closed to team-only runs")
	}
}

func fakeVexDB(t *testing.T, name string) {
	os.MkdirAll(hubsDir(), 0o755)
	os.WriteFile(vexDBPath(name), []byte("x"), 0o644)
}

func TestVectorHitsMergeWithKeywordHits(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	mine := privateHub("personal", Note{ID: "P1", Title: "Weekend plans", Kind: "note", Path: "/x/p1.md", Summary: "trail running"})
	out, _ := buildFixture(t, mine)
	db, _ := OpenIndex(out)
	defer db.Close()
	fakeVex(t, `[{"path":"/x/p1.md"},{"path":"/x/gone.md"}]`)
	fakeVexDB(t, "personal")
	on := true
	hubs := []Hub{{Name: "personal", Visibility: "private", Vectors: &on, Format: "plain"}}
	keys := func(cards []Card) string {
		var k []string
		for _, c := range cards {
			k = append(k, c.Key)
		}
		return strings.Join(k, ",")
	}
	cards, _, _ := searchAll(db, hubs, searchOpts{Query: "idempotency charges", Limit: 10})
	if got := keys(cards); !strings.Contains(got, "personal/P1") || !strings.Contains(got, "team/01J9ZK3Q7R8M2V5X1B4N6D8F0A") || strings.Contains(got, "gone") {
		t.Fatalf("vector hit merged, ghost dropped: %s", got)
	}
	cards, _, _ = searchAll(db, hubs, searchOpts{Query: "idempotency charges", Limit: 10, Scope: scope{Repo: "rumbaw"}})
	if strings.Contains(keys(cards), "personal") {
		t.Fatal("a narrowed search leaves vectors out")
	}
	cards, _, _ = searchAll(db, hubs, searchOpts{Query: "idempotency charges", Limit: 10, Scope: scope{TeamOnly: true}})
	if strings.Contains(keys(cards), "personal") {
		t.Fatal("team-only leaves private vectors out")
	}
}

func TestVectorSearchTimesOut(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	bin := filepath.Join(t.TempDir(), "vex")
	os.WriteFile(bin, []byte("#!/bin/sh\nsleep 30\n"), 0o755)
	t.Setenv("CTX_VEX_BIN", bin)
	fakeVexDB(t, "personal")
	old := vexSearchTimeout
	vexSearchTimeout = 300 * time.Millisecond
	defer func() { vexSearchTimeout = old }()
	start := time.Now()
	on := true
	if p := vectorSearch(Hub{Name: "personal", Vectors: &on}, "q", 5); p != nil {
		t.Fatalf("paths from a hung vex: %v", p)
	}
	if time.Since(start) > 3*time.Second {
		t.Fatalf("waited %v", time.Since(start))
	}
}

func TestRRFKeepsOrderAndBreaksTiesByHub(t *testing.T) {
	a := []Card{{Key: "team/A", Hub: "team"}}
	b := []Card{{Key: "proj:B", Hub: "proj"}}
	if got := rrf([][]Card{a, b}, map[string]int{"proj": 2}); got[0].Key != "proj:B" {
		t.Fatalf("a tie goes to the preferred hub: %+v", got)
	}
	if got := rrf([][]Card{a, b}, nil); got[0].Key != "team/A" {
		t.Fatalf("no preference keeps first-seen order: %+v", got)
	}
	one := rrf([][]Card{{{Key: "x/1"}, {Key: "x/2"}, {Key: "x/3"}}}, nil)
	if one[0].Key != "x/1" || one[2].Key != "x/3" {
		t.Fatal("a single list keeps its order")
	}
}

// A hub with vectors gets a keyword vote and a vector vote; a hub without them must not lose its best match
// to a weaker one only because the other hub votes twice.
func TestHubsWithoutVectorsAreNotOutrankedByVectorHubs(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	mine := privateHub("personal", Note{ID: "P1", Title: "Weekend plans", Kind: "note", Path: "/x/p1.md", Summary: "card charges on the trip"})
	out, _ := buildFixture(t, mine)
	db, _ := OpenIndex(out)
	defer db.Close()
	fakeVex(t, `[{"path":"/x/p1.md"}]`)
	fakeVexDB(t, "personal")
	on := true
	hubs := []Hub{{Name: "personal", Visibility: "private", Vectors: &on, Format: "plain"}}
	cards, _, _ := searchAll(db, hubs, searchOpts{Query: "idempotency charges", Limit: 10})
	if len(cards) < 2 || cards[0].Key != "team/01J9ZK3Q7R8M2V5X1B4N6D8F0A" {
		var k []string
		for _, c := range cards {
			k = append(k, fmt.Sprintf("%s %.4f", c.Key, c.Score))
		}
		t.Fatalf("the best keyword match leads when its hub has no vectors: %v", k)
	}
}

// A hub with many matching notes must not push another hub's best match out of the results.
func TestABigHubCannotCrowdOutAnotherHubsBestMatch(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	var notes []Note
	for i := 0; i < 70; i++ {
		notes = append(notes, Note{ID: fmt.Sprintf("B%02d", i), Title: fmt.Sprintf("Charges ledger %d", i), Kind: "note",
			Path: fmt.Sprintf("/x/b%02d.md", i), Summary: "charges and more charges"})
	}
	out, _ := buildFixture(t, privateHub("big", notes...))
	db, _ := OpenIndex(out)
	defer db.Close()
	cards, _, _ := searchAll(db, nil, searchOpts{Query: "charges", Limit: 10})
	var k []string
	for _, c := range cards {
		k = append(k, c.Key)
		if c.Key == "team/01J9ZK3Q7R8M2V5X1B4N6D8F0A" {
			return
		}
	}
	t.Fatalf("the team hub's best match is in the top 10: %v", k)
}
