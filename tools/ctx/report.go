package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

// entryTally is the usage ladder for one entry: offered (pointer) → found (search hit) → used (ctx get)
// → reused (its terms appeared in a later edit or command) or suspect (a command using it failed).
// wrong/stale/ignored come from explicit `ctx feedback` with evidence.
type entryTally struct {
	Offered int `json:"offered"`
	Found   int `json:"found"`
	Used    int `json:"used"`
	Reused  int `json:"reused"`
	Suspect int `json:"suspect"`
	Wrong   int `json:"wrong"`
	Stale   int `json:"stale"`
	Ignored int `json:"ignored"`
}

type reportData struct {
	Calls      map[string]int
	ZeroResult []string
	TopQueries []string
	Lines      int
	Entries    map[string]*entryTally
	Sources    map[string]int
}

func (r *reportData) tally(id string) *entryTally {
	id = normalizeKey(id)
	if r.Entries[id] == nil {
		r.Entries[id] = &entryTally{}
	}
	return r.Entries[id]
}

func stringList(v any) []string {
	var out []string
	if arr, ok := v.([]any); ok {
		for _, x := range arr {
			if s, ok := x.(string); ok {
				out = append(out, s)
			}
		}
	}
	return out
}

func summarise(lines []string) reportData {
	r := reportData{Calls: map[string]int{}, Entries: map[string]*entryTally{}, Sources: map[string]int{}}
	counts := map[string]int{}
	offered := map[string]bool{} // (session, id): a pointer shown several times in one session is one offer
	for _, l := range lines {
		var rec map[string]any
		if json.Unmarshal([]byte(l), &rec) != nil {
			continue
		}
		r.Lines++
		cmd, _ := rec["cmd"].(string)
		r.Calls[cmd]++
		switch cmd {
		case "search":
			q, _ := rec["query"].(string)
			counts[q]++
			ids := stringList(rec["results"])
			if res, ok := rec["results"].([]any); ok && len(res) == 0 {
				r.ZeroResult = append(r.ZeroResult, q)
			}
			for _, id := range ids {
				r.tally(id).Found++
			}
		case "route":
			sess, _ := rec["session"].(string)
			for _, id := range stringList(rec["ids"]) {
				if key := sess + "/" + id; !offered[key] {
					offered[key] = true
					r.tally(id).Offered++
				}
			}
		case "get":
			if id, _ := rec["id"].(string); id != "" {
				r.tally(id).Used++
			}
		case "howto":
			if s, _ := rec["source"].(string); s != "" {
				r.Sources[s]++
			}
		case "feedback":
			target, _ := rec["target"].(string)
			verdict, _ := rec["verdict"].(string)
			if strings.HasPrefix(target, "source:") {
				if verdict == "used" {
					r.Sources[strings.TrimPrefix(target, "source:")]++
				}
				continue
			}
			t := r.tally(target)
			switch verdict {
			case "reused":
				t.Reused++
			case "suspect":
				t.Suspect++
			case "wrong":
				t.Wrong++
			case "stale":
				t.Stale++
			case "ignored":
				t.Ignored++
			}
		}
	}
	for q := range counts {
		r.TopQueries = append(r.TopQueries, q)
	}
	sort.Slice(r.TopQueries, func(i, j int) bool {
		if counts[r.TopQueries[i]] != counts[r.TopQueries[j]] {
			return counts[r.TopQueries[i]] > counts[r.TopQueries[j]]
		}
		return r.TopQueries[i] < r.TopQueries[j]
	})
	if len(r.TopQueries) > 10 {
		r.TopQueries = r.TopQueries[:10]
	}
	return r
}

// rank: proven = reused at least once; ignored = offered ≥3 times and never used; suspect = any suspect/wrong flag.
func rank(r reportData) (proven, ignored, suspect []string) {
	ids := make([]string, 0, len(r.Entries))
	for id := range r.Entries {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	for _, id := range ids {
		t := r.Entries[id]
		if t.Reused > 0 {
			proven = append(proven, id)
		}
		if t.Offered >= 3 && t.Used == 0 {
			ignored = append(ignored, id)
		}
		if t.Suspect > 0 || t.Wrong > 0 {
			suspect = append(suspect, id)
		}
	}
	return
}

// sessionFilter resolves --session: "current" is this Claude Code session and is an error outside one,
// so a report never silently widens to everything.
func sessionFilter(flag string) (string, error) {
	if flag != "current" {
		return flag, nil
	}
	if s := sessionID(); s != "" {
		return s, nil
	}
	return "", fmt.Errorf("--session current: not inside a Claude Code session (CLAUDE_CODE_SESSION_ID unset)")
}

// readLog returns log lines, optionally only today's and only the current session's.
func readLog(today bool, session string) ([]string, error) {
	files, _ := filepath.Glob(filepath.Join(logDir(), "*.jsonl"))
	var lines []string
	day := time.Now().UTC().Format("2006-01-02")
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			continue
		}
		for _, l := range strings.Split(string(b), "\n") {
			if l == "" || (today && !strings.Contains(l, `"ts":"`+day)) {
				continue
			}
			if session != "" && !strings.Contains(l, `"session":"`+session+`"`) {
				continue
			}
			lines = append(lines, l)
		}
	}
	return lines, nil
}

func printReport(r reportData) {
	fmt.Printf("ctx report: %d calls\n", r.Lines)
	for _, c := range []string{"search", "get", "related", "route", "howto", "feedback", "sync"} {
		if r.Calls[c] > 0 {
			fmt.Printf("  %-8s %d\n", c, r.Calls[c])
		}
	}
	proven, ignored, suspect := rank(r)
	if len(r.Entries) > 0 {
		fmt.Println("entries (offered/found/used/reused/suspect/wrong):")
		ids := make([]string, 0, len(r.Entries))
		for id := range r.Entries {
			ids = append(ids, id)
		}
		sort.Slice(ids, func(i, j int) bool {
			a, b := r.Entries[ids[i]], r.Entries[ids[j]]
			if a.Reused != b.Reused {
				return a.Reused > b.Reused
			}
			if a.Used != b.Used {
				return a.Used > b.Used
			}
			return ids[i] < ids[j]
		})
		for _, id := range ids {
			t := r.Entries[id]
			fmt.Printf("  %s  %d/%d/%d/%d/%d/%d\n", id, t.Offered, t.Found, t.Used, t.Reused, t.Suspect, t.Wrong)
		}
	}
	if len(proven) > 0 {
		fmt.Println("proven (reused in an edit or command): " + strings.Join(proven, " "))
	}
	if len(ignored) > 0 {
		fmt.Println("ignored (offered 3+ times, never fetched): " + strings.Join(ignored, " "))
	}
	if len(suspect) > 0 {
		fmt.Println("suspect/wrong (check or dispute): " + strings.Join(suspect, " "))
	}
	if len(r.Sources) > 0 {
		names := make([]string, 0, len(r.Sources))
		for n := range r.Sources {
			names = append(names, n)
		}
		sort.Strings(names)
		fmt.Println("sources:")
		for _, n := range names {
			fmt.Printf("  %-12s %d\n", n, r.Sources[n])
		}
	}
	if len(r.ZeroResult) > 0 {
		fmt.Println("zero-result queries (candidates for new entries or synonyms):")
		for _, q := range r.ZeroResult {
			fmt.Println("  - " + q)
		}
	}
	if len(r.TopQueries) > 0 {
		fmt.Println("top queries:")
		for _, q := range r.TopQueries {
			fmt.Println("  - " + q)
		}
	}
}

// reportJSON is the machine-readable report for the mod's pane and the promote skill.
func reportJSON(r reportData) []byte {
	proven, ignored, suspect := rank(r)
	out := map[string]any{"calls": r.Calls, "lines": r.Lines, "entries": r.Entries, "sources": r.Sources,
		"zero_result": r.ZeroResult, "top_queries": r.TopQueries, "proven": proven, "ignored": ignored, "suspect": suspect}
	b, _ := json.MarshalIndent(out, "", " ")
	return append(b, '\n')
}

// normalizeKey reads a bare ULID logged before hubs existed as a team-hub key.
func normalizeKey(id string) string {
	if ulidRe.MatchString(id) {
		return "team/" + id
	}
	return id
}
