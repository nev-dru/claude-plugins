package main

import (
	"fmt"
	"strings"
)

// scope narrows search and list to one repo and/or labels before ranking, so a growing hub is searched
// per project instead of as a whole. It filters in SQL: a filter applied after the top-N would silently
// drop matches once the hub is large.
type scope struct {
	Repo     string    // repo:<Repo> or any path:<Repo>//… in applies_to
	Labels   []labelKV // every one must match (AND)
	Kind     string    // entry kind
	Hubs     []string  // only these hubs (none = every hub)
	TeamOnly bool      // leave out private hubs (unattended runs)
}

type labelKV struct{ Key, Value string }

// labelFlags collects repeated --label facet=value flags.
type labelFlags []labelKV

func (l *labelFlags) String() string {
	parts := make([]string, len(*l))
	for i, kv := range *l {
		parts[i] = kv.Key + "=" + kv.Value
	}
	return strings.Join(parts, ",")
}

func (l *labelFlags) Set(s string) error {
	k, v, ok := strings.Cut(s, "=")
	k, v = strings.TrimSpace(k), strings.TrimSpace(v)
	if !ok || k == "" || v == "" {
		return fmt.Errorf("--label wants facet=value (e.g. domain=payments), got %q", s)
	}
	*l = append(*l, labelKV{k, v})
	return nil
}

// sql returns " AND …" conditions on the entries table aliased e, with their arguments.
func (s scope) sql() (string, []any) {
	var b strings.Builder
	var args []any
	if s.Repo != "" {
		prefix := "path:" + s.Repo + "//"
		b.WriteString(" AND EXISTS (SELECT 1 FROM json_each(e.applies_to) j WHERE j.value = ? OR substr(j.value, 1, ?) = ?)")
		args = append(args, "repo:"+s.Repo, len(prefix), prefix)
	}
	for _, kv := range s.Labels {
		b.WriteString(" AND EXISTS (SELECT 1 FROM json_each(e.labels) f, json_each(f.value) v WHERE f.key = ? AND v.value = ?)")
		args = append(args, kv.Key, kv.Value)
	}
	if s.Kind != "" {
		b.WriteString(" AND e.kind = ?")
		args = append(args, s.Kind)
	}
	if len(s.Hubs) > 0 {
		b.WriteString(" AND e.hub IN (" + strings.TrimSuffix(strings.Repeat("?,", len(s.Hubs)), ",") + ")")
		for _, h := range s.Hubs {
			args = append(args, h)
		}
	}
	if s.TeamOnly {
		b.WriteString(" AND e.visibility = 'team'")
	}
	return b.String(), args
}

// describe is the filter as a reader sees it, e.g. "repo rumbaw · domain=payments"; "" when unfiltered.
func (s scope) describe() string {
	var parts []string
	if s.Repo != "" {
		parts = append(parts, "repo "+s.Repo)
	}
	for _, kv := range s.Labels {
		parts = append(parts, kv.Key+"="+kv.Value)
	}
	if s.Kind != "" {
		parts = append(parts, "kind "+s.Kind)
	}
	if len(s.Hubs) > 0 {
		parts = append(parts, "hub "+strings.Join(s.Hubs, ","))
	}
	return strings.Join(parts, " · ")
}

// narrowed reports a repo, label or kind filter: such a search asks about one area of the team's notes, so
// vector hubs and query hubs stay out of it.
func (s scope) narrowed() bool { return s.Repo != "" || len(s.Labels) > 0 || s.Kind != "" }

// listFlag collects a repeatable, comma-separable flag such as --hub a --hub b,c.
type listFlag []string

func (l *listFlag) String() string { return strings.Join(*l, ",") }

// splitList splits a comma-separated value into trimmed, non-empty parts.
func splitList(s string) []string {
	var out []string
	for _, p := range strings.Split(s, ",") {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}

func (l *listFlag) Set(s string) error { *l = append(*l, splitList(s)...); return nil }
