package main

import (
	"database/sql"
	"encoding/json"
	"path/filepath"
	"sort"
	"strings"
	"sync"
)

// hubSelected says whether a hub takes part in a search: team-only runs see team hubs, and --hub narrows.
func hubSelected(h Hub, sc scope) bool {
	if sc.TeamOnly && h.Visibility != "team" {
		return false
	}
	if len(sc.Hubs) == 0 {
		return true
	}
	for _, n := range sc.Hubs {
		if n == h.Name {
			return true
		}
	}
	return false
}

// cardsForPaths turns vector hits (file paths) into cards from the index; a path no longer indexed is dropped.
func cardsForPaths(db *sql.DB, paths []string, sc scope) []Card {
	scopeF, args := sc.sql()
	var out []Card
	for _, p := range paths {
		var c Card
		q := `SELECT ` + cardCols + ` FROM entries e WHERE e.path = ? AND ` + visibleStatus + scopeF
		if db.QueryRow(q, append([]any{p}, args...)...).Scan(c.fields()...) == nil {
			out = append(out, c)
		}
	}
	return out
}

// rrf merges ranked lists by reciprocal rank fusion (k = 60). Ties go to the preferred hub, then to the order
// in which cards were first seen.
func rrf(lists [][]Card, prefer map[string]int) []Card {
	score := map[string]float64{}
	first := map[string]Card{}
	order := map[string]int{}
	for _, l := range lists {
		for rank, c := range l {
			score[c.Key] += 1.0 / float64(60+rank+1)
			if _, ok := first[c.Key]; !ok {
				first[c.Key] = c
				order[c.Key] = len(order)
			}
		}
	}
	keys := make([]string, 0, len(first))
	for k := range first {
		keys = append(keys, k)
	}
	sort.Slice(keys, func(i, j int) bool {
		a, b := keys[i], keys[j]
		if score[a] != score[b] {
			return score[a] > score[b]
		}
		if pa, pb := prefer[first[a].Hub], prefer[first[b].Hub]; pa != pb {
			return pa > pb
		}
		return order[a] < order[b]
	})
	out := make([]Card, len(keys))
	for i, k := range keys {
		c := first[k]
		c.Score = score[k]
		out[i] = c
	}
	return out
}

// searchAll ranks each hub's keyword hits from the combined index and, for a search not narrowed to a repo,
// label, kind or path, vector hits from each vector hub and results from each query hub, merged by reciprocal
// rank fusion.
// A failing query hub is skipped and named in the returned notes.
func searchAll(db *sql.DB, hubs []Hub, o searchOpts) ([]Card, []string, error) {
	limit := o.Limit
	if limit <= 0 {
		limit = 10
	}
	kwOpts := o
	kwOpts.Limit = 200
	kw, err := search(db, kwOpts)
	if err != nil {
		return nil, nil, err
	}
	byHub := map[string][]Card{}
	var notes []string
	if !o.Scope.narrowed() && o.Kind == "" && o.PathGlob == "" && strings.TrimSpace(o.Query) != "" {
		var mu sync.Mutex
		var wg sync.WaitGroup
		for _, h := range hubs {
			if !hubSelected(h, o.Scope) {
				continue
			}
			switch {
			case h.Format == "query":
				wg.Add(1)
				go func(h Hub) {
					defer wg.Done()
					hits, err := runQuery(h, h.Query, "{q}", o.Query)
					recordQueryState(h.Name, err)
					mu.Lock()
					defer mu.Unlock()
					if err != nil {
						notes = append(notes, h.Name+": "+err.Error())
						return
					}
					var cards []Card
					for _, x := range hits {
						cards = append(cards, x.Card)
					}
					byHub[h.Name] = cards
				}(h)
			case h.vectorsOn():
				wg.Add(1)
				go func(h Hub) {
					defer wg.Done()
					cards := cardsForPaths(db, vectorSearch(h, o.Query, 20), scope{Hubs: []string{h.Name}, TeamOnly: o.Scope.TeamOnly})
					mu.Lock()
					byHub[h.Name] = cards
					mu.Unlock()
				}(h)
			}
		}
		wg.Wait()
	}
	var lists [][]Card
	for _, l := range keywordLists(kw, 20) {
		lists = append(lists, l)
		if len(byHub[l[0].Hub]) == 0 {
			lists = append(lists, l) // no vector or query vote: its keyword rank stands in
		}
	}
	names := make([]string, 0, len(byHub))
	for n := range byHub {
		names = append(names, n)
	}
	sort.Strings(names)
	for _, n := range names {
		lists = append(lists, byHub[n])
	}
	sort.Strings(notes)
	merged := mergeCopies(rrf(lists, o.Prefer))
	if len(merged) > limit {
		merged = merged[:limit]
	}
	annotateDrift(db, merged, o.Scope.TeamOnly)
	return merged, notes, nil
}

// kwFloor drops keyword hits whose bm25 is under this share of the best hit's (0.2 to 0.5 scored the same on
// the labelled set, 0 scored lower: weak matches from every hub took top-ten places).
const kwFloor = 0.3

// keywordLists splits keyword hits (best first) into one ranked list per hub, hubs in order of their best hit,
// at most perHub each, dropping hits far weaker than the best one overall. Each hub ranks its own notes, so a
// hub with many long documents cannot push a smaller hub's best match out of the results.
func keywordLists(kw []Card, perHub int) [][]Card {
	var order []string
	byHub := map[string][]Card{}
	for _, c := range kw {
		if c.Score > kw[0].Score*kwFloor { // bm25 scores are negative: lower is better
			continue
		}
		if _, ok := byHub[c.Hub]; !ok {
			order = append(order, c.Hub)
		}
		if len(byHub[c.Hub]) < perHub {
			byHub[c.Hub] = append(byHub[c.Hub], c)
		}
	}
	out := make([][]Card, 0, len(order))
	for _, h := range order {
		out = append(out, byHub[h])
	}
	return out
}

// preferHubs weights hubs for tie-breaks: the hub the working directory is inside (2), and hubs whose HUB.md
// applies_to names the current repo (1).
func preferHubs(db *sql.DB, hubs []Hub, cwd, repo string) map[string]int {
	out := map[string]int{}
	if rows, err := db.Query(`SELECT name, COALESCE(applies_to,'[]') FROM hubs`); err == nil {
		for rows.Next() {
			var n, at string
			if rows.Scan(&n, &at) != nil {
				continue
			}
			var refs []string
			json.Unmarshal([]byte(at), &refs)
			for _, r := range refs {
				if repo != "" && r == "repo:"+repo {
					out[n] = 1
				}
			}
		}
		rows.Close()
	}
	for _, h := range hubs {
		if root := h.Root(); root != "" && (cwd == root || strings.HasPrefix(cwd, root+string(filepath.Separator))) {
			out[h.Name] = 2
		}
	}
	return out
}
