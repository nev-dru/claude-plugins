package main

import (
	"strings"
	"testing"
)

const linkedID = "01M4B9ABCDEFGHJKMNPQRSTVW9"
const genA = "01M4C2ABCDEFGHJKMNPQRSTVW1"
const genB = "01M4C2ABCDEFGHJKMNPQRSTVW2"

func linkedNote(title, body, stamp string) Note {
	return Note{ID: linkedID, Kind: "decision", Title: title, Summary: title, Body: body, Copy: stamp}
}

func TestCopyDrift(t *testing.T) {
	rows := []copyRow{
		{Hub: "orbit", Key: "orbit/X", Stamp: copyStamp(genA, "Seven."), BodyHash: bodyHash("Seven.")},
		{Hub: "team", Key: "team/X", Stamp: copyStamp(genA, "Seven tries."), BodyHash: bodyHash("Seven tries.")},
	}
	if d := copyDrift(rows, "team/X"); d != "" {
		t.Fatalf("in step: %q", d)
	}
	rows[0].BodyHash = bodyHash("Eight.") // edited on its own in Obsidian
	if d := copyDrift(rows, "team/X"); d != "may be out of date (orbit copy edited)" {
		t.Fatalf("%q", d)
	}
	if d := copyDrift(rows, "orbit/X"); d != "" {
		t.Fatalf("the edited copy itself is not flagged: %q", d)
	}
	rows[0] = copyRow{Hub: "orbit", Key: "orbit/X", Stamp: copyStamp(genB, "Eight."), BodyHash: bodyHash("Eight.")}
	if d := copyDrift(rows, "team/X"); d != "out of date: a newer copy exists" {
		t.Fatalf("an older generation is out of date: %q", d)
	}
	rows[1].BodyHash = bodyHash("Seven  tries.\r\n")
	rows[1].Stamp = copyStamp(genB, "Seven tries.")
	if d := copyDrift(rows, "orbit/X"); d != "" {
		t.Fatalf("whitespace is not an edit: %q", d)
	}
}

func TestSearchMergesLinkedCopies(t *testing.T) {
	idx, _ := buildFixture(t,
		privateHub("orbit", linkedNote("Retry budget is seven attempts", "Seven.", copyStamp(genA, "Seven."))),
		privateHub("notes", linkedNote("Retry budget is seven attempts", "Seven tries.", copyStamp(genA, "Seven tries."))))
	db, err := OpenIndex(idx)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	cards, _, err := searchAll(db, nil, searchOpts{Query: "retry budget seven attempts", Limit: 10})
	if err != nil {
		t.Fatal(err)
	}
	var hits []Card
	for _, c := range cards {
		if c.ID == linkedID {
			hits = append(hits, c)
		}
	}
	if len(hits) != 1 || len(hits[0].Also) != 1 {
		t.Fatalf("one card for linked copies: %+v", hits)
	}
	if out := renderCard(hits[0]); !strings.Contains(out, "· also in "+hits[0].Also[0]) {
		t.Fatalf("%s", out)
	}
}

func TestDriftShowsOnCards(t *testing.T) {
	idx, _ := buildFixture(t,
		privateHub("orbit", linkedNote("Retry budget is seven attempts", "Eight.", copyStamp(genA, "Seven."))),
		privateHub("notes", linkedNote("Retry budget is seven attempts", "Seven tries.", copyStamp(genA, "Seven tries."))))
	db, _ := OpenIndex(idx)
	defer db.Close()
	cards := []Card{{Key: "notes/" + linkedID, ID: linkedID, Hub: "notes", Copy: "x"}}
	annotateDrift(db, cards)
	if cards[0].Drift != "may be out of date (orbit copy edited)" || !strings.Contains(renderCard(cards[0]), "⚠ may be out of date") {
		t.Fatalf("%+v", cards[0])
	}
}

func TestGetPicksPreferredCopy(t *testing.T) {
	idx, _ := buildFixture(t,
		privateHub("orbit", linkedNote("Retry budget", "Seven.", copyStamp(genA, "Seven."))),
		privateHub("notes", linkedNote("Retry budget", "Seven tries.", copyStamp(genA, "Seven tries."))))
	db, _ := OpenIndex(idx)
	defer db.Close()
	out, err := getCopy(db, linkedID, "", true, 0, map[string]int{"orbit": 3})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(out, "[orbit/"+linkedID+"]") || !strings.Contains(out, "Also in: notes/"+linkedID) {
		t.Fatalf("%s", out)
	}
	out, _ = getCopy(db, linkedID, "", true, 0, map[string]int{})
	if !strings.HasPrefix(out, "[notes/"+linkedID+"]") {
		t.Fatalf("with no preference the copies go by hub name: %s", out)
	}
	if _, err := get(db, linkedID, "", true, 0); err != nil {
		t.Fatalf("get keeps working for linked copies: %v", err)
	}
	if p := copyPreference(map[string]int{"orbit": 2, "x": 1}, "team"); p["orbit"] != 3 || p["x"] != 2 || p["team"] != 1 {
		t.Fatalf("%v", p)
	}
}
