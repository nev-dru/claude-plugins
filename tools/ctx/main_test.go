package main

import (
	"flag"
	"reflect"
	"testing"
)

func newGetFlags() *flag.FlagSet {
	fs := flag.NewFlagSet("get", flag.ContinueOnError)
	fs.String("section", "", "")
	fs.Bool("full", false, "")
	fs.Int("max-tokens", 1500, "")
	fs.Int("limit", 10, "")
	fs.Bool("history", false, "")
	fs.Bool("json", false, "")
	return fs
}

// The tool's own hint says `ctx get ID --section <name>`; Go's flag package stops at the first positional,
// so flags must be separated from positionals wherever they appear.
func TestSplitArgsInterspersed(t *testing.T) {
	cases := []struct {
		in, flags, pos []string
	}{
		{[]string{"ID", "--section", "Do"}, []string{"--section", "Do"}, []string{"ID"}},
		{[]string{"ID", "--full"}, []string{"--full"}, []string{"ID"}},
		{[]string{"python", "version", "--history", "--json"}, []string{"--history", "--json"}, []string{"python", "version"}},
		{[]string{"--limit", "5", "foo", "bar"}, []string{"--limit", "5"}, []string{"foo", "bar"}},
		{[]string{"foo", "--limit=5"}, []string{"--limit=5"}, []string{"foo"}},
		{[]string{"-x", "is", "unknown"}, nil, []string{"-x", "is", "unknown"}}, // unknown flag-looking token stays in the query
	}
	for _, c := range cases {
		flags, pos := splitArgs(newGetFlags(), c.in)
		if !reflect.DeepEqual(flags, c.flags) || !reflect.DeepEqual(pos, c.pos) {
			t.Errorf("splitArgs(%v) = %v %v, want %v %v", c.in, flags, pos, c.flags, c.pos)
		}
	}
}

func TestLogSessionFromClaudeCodeEnv(t *testing.T) {
	t.Setenv("CLAUDE_CODE_SESSION_ID", "sess-1")
	t.Setenv("CLAUDE_SESSION_ID", "")
	if got := sessionID(); got != "sess-1" {
		t.Fatalf("sessionID() = %q, want sess-1", got)
	}
	t.Setenv("CLAUDE_CODE_SESSION_ID", "")
	t.Setenv("CLAUDE_SESSION_ID", "legacy")
	if got := sessionID(); got != "legacy" {
		t.Fatalf("sessionID() fallback = %q, want legacy", got)
	}
}
