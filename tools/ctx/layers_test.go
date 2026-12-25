package main

import (
	"os"
	"path/filepath"
	"testing"
)

// fakeVex installs a stand-in vex that prints the given JSON for any search.
func fakeVex(t *testing.T, json string) {
	t.Helper()
	dir := t.TempDir()
	bin := filepath.Join(dir, "vex")
	os.WriteFile(bin, []byte("#!/bin/sh\ncat <<'JSON'\n"+json+"\nJSON\n"), 0o755)
	t.Setenv("CTX_VEX_BIN", bin)
}

func TestHubProjectGetSaysWhereItIsOnThisMachine(t *testing.T) {
	home, _ := personalHome(t)
	proj := filepath.Join(home, ".config", "ctx", "local", "projects")
	os.MkdirAll(proj, 0o755)
	os.WriteFile(filepath.Join(proj, "P-code-alpha.md"), []byte("---\nid: P-code-alpha\npath: /x/code/alpha\nremote: git@github.com:me/alpha.git\n---\n"), 0o644)
	if l := localLocation([]string{"https://github.com/me/alpha"}); l != "On this machine: /x/code/alpha" {
		t.Fatalf("cloned: %q", l)
	}
	if l := localLocation([]string{"https://github.com/me/beta"}); l != "Not cloned on this machine: git clone https://github.com/me/beta" {
		t.Fatalf("not cloned: %q", l)
	}
}
