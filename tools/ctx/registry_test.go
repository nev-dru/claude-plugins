package main

import (
	"bytes"
	"io"
	"os"
	"strings"
	"testing"
)

func TestRegistryKeepsTopLevelSettings(t *testing.T) {
	syncHome(t, &Hub{Name: "personal", Path: "~/.config/ctx/local", Mode: "editable", Format: "builtin:ctx-personal"})
	if err := saveRegistryExtras(registryExtras{DefaultHub: "personal", Block: []string{`(?i)\bacme\b`}}); err != nil {
		t.Fatal(err)
	}
	hs, err := loadHubs()
	if err != nil {
		t.Fatal(err)
	}
	hs = append(hs, &Hub{Name: "notes", Path: t.TempDir()})
	if err := saveHubs(hs); err != nil { // what ctx hub add|set|remove do
		t.Fatal(err)
	}
	e := loadRegistryExtras()
	if e.DefaultHub != "personal" || len(e.Block) != 1 || e.Block[0] != `(?i)\bacme\b` {
		t.Fatalf("saving the hubs dropped the top-level settings: %+v", e)
	}
	if hs2, _ := loadHubs(); findHub(hs2, "notes") == nil {
		t.Fatal("hub lost")
	}
}

func TestDefaultHubResolution(t *testing.T) {
	personal := Hub{Name: "personal", Mode: "editable", Format: "builtin:ctx-personal", Visibility: "private"}
	team := Hub{Name: "team", Mode: "editable", Format: "builtin:ctx-agent", Visibility: "team"}
	docs := Hub{Name: "docs", Mode: "read-only", Format: "hub", Visibility: "private"}
	cases := []struct {
		setting string
		hubs    []Hub
		want    string
		warn    string
	}{
		{"", []Hub{personal, team}, "personal", ""},
		{"none", []Hub{personal, team}, "", ""},
		{"docs", []Hub{personal, docs}, "", "read-only"},
		{"gone", []Hub{personal}, "", "not a registered hub"},
		{"", []Hub{team}, "", ""},
		{"team", []Hub{personal, team}, "team", ""},
	}
	for _, c := range cases {
		got, warn := defaultHub(c.hubs, c.setting)
		if got != c.want || (c.warn == "") != (warn == "") || !strings.Contains(warn, c.warn) {
			t.Errorf("defaultHub(%q) = %q, %q; want %q, warning containing %q", c.setting, got, warn, c.want, c.warn)
		}
	}
}

func TestMainTeamHub(t *testing.T) {
	agent := func(n string) Hub { return Hub{Name: n, Format: "builtin:ctx-agent"} }
	cases := []struct {
		hubs []Hub
		want string
	}{
		{[]Hub{agent("team")}, "team"},
		{[]Hub{agent("kb")}, "kb"},
		{[]Hub{agent("kb"), agent("kb2")}, ""},
		{[]Hub{agent("kb"), agent("team")}, "team"},
		{[]Hub{{Name: "orbit", Format: "hub"}}, ""},
	}
	for _, c := range cases {
		if got := mainTeamHub(c.hubs); got != c.want {
			t.Errorf("mainTeamHub(%v) = %q, want %q", c.hubs, got, c.want)
		}
	}
}

func TestWritableHub(t *testing.T) {
	for _, c := range []struct {
		h    Hub
		want bool
	}{
		{Hub{Mode: "editable", Format: "hub"}, true},
		{Hub{Mode: "editable", Format: "builtin:ctx-agent"}, true},
		{Hub{Mode: "editable", Format: "builtin:ctx-personal"}, true},
		{Hub{Mode: "editable", Format: "local"}, false},
		{Hub{Mode: "editable", Format: "plain"}, false},
		{Hub{Mode: "editable", Format: "draft"}, false},
		{Hub{Mode: "read-only", Format: "hub"}, false},
		{Hub{Mode: "read-only", Format: "builtin:claude-memory"}, false},
	} {
		if got := writableHub(c.h); got != c.want {
			t.Errorf("writableHub(%+v) = %v", c.h, got)
		}
	}
}

func TestHubDefaultCommand(t *testing.T) {
	syncHome(t,
		&Hub{Name: "personal", Path: "~/.config/ctx/local", Mode: "editable", Format: "builtin:ctx-personal"},
		&Hub{Name: "docs", Path: "~/docs", Format: "hub"})
	var out bytes.Buffer
	hubOut = &out
	defer func() { hubOut = osStdout() }()
	if err := hubCommand([]string{"default", "docs"}); err == nil || !strings.Contains(err.Error(), "read-only") {
		t.Fatalf("a read-only default must be refused, got %v", err)
	}
	if err := hubCommand([]string{"default", "personal"}); err != nil {
		t.Fatal(err)
	}
	if loadRegistryExtras().DefaultHub != "personal" {
		t.Fatal("not saved")
	}
	if err := hubCommand([]string{"default", "none"}); err != nil || loadRegistryExtras().DefaultHub != "none" {
		t.Fatalf("none: %v", err)
	}
}

func TestBadPatterns(t *testing.T) {
	bad := badPatterns([]string{`(?i)acme`, `(`})
	if len(bad) != 1 || !strings.HasPrefix(bad[0], "(") {
		t.Fatalf("%v", bad)
	}
}

// osStdout restores hubOut after a test redirected it.
func osStdout() io.Writer { return os.Stdout }
