package main

import (
	"bytes"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"gopkg.in/yaml.v3"
)

// Tests for the public install: a person with no access to the owner's repositories installs the plugin and
// joins a shared hub by its git address. They cover what ctx says when git refuses, that one repository is
// registered once however often it is added, that a registry already on the computer stays as it is, and
// that a new entry names no team or repository.

// What git 2.39 printed for a clone with no credentials, read from the real hosts.
const (
	refusedHTTPSGitHub = "fatal: could not read Username for 'https://github.com': terminal prompts disabled"
	refusedHTTPSGitLab = "fatal: could not read Username for 'https://gitlab.com': terminal prompts disabled"
	refusedSSHGitLab   = "git@gitlab.com: Permission denied (publickey).\nfatal: Could not read from remote repository.\n\nPlease make sure you have the correct access rights\nand the repository exists."
	unresolvedHost     = "fatal: unable to access 'https://no-such-host.invalid/team/notes.git/': Could not resolve host: no-such-host.invalid"
)

// refusingGit puts a git stand-in first on the PATH. It answers the named subcommand with a host's refusal
// and git's status 128, and hands every other call to the real git.
func refusingGit(t *testing.T, subcommand, refusal string) {
	t.Helper()
	real, err := exec.LookPath("git")
	if err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, "refusal.txt"), refusal+"\n")
	script := "#!/bin/sh\nfor a in \"$@\"; do\n  if [ \"$a\" = \"$REFUSE\" ]; then cat \"$REFUSAL\" >&2; exit 128; fi\ndone\nexec \"$REAL_GIT\" \"$@\"\n"
	if err := os.WriteFile(filepath.Join(dir, "git"), []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("REFUSE", subcommand)
	t.Setenv("REFUSAL", filepath.Join(dir, "refusal.txt"))
	t.Setenv("REAL_GIT", real)
	t.Setenv("PATH", dir+string(os.PathListSeparator)+os.Getenv("PATH"))
}

func captureHubOut(t *testing.T) *bytes.Buffer {
	t.Helper()
	var out bytes.Buffer
	hubOut = &out
	t.Cleanup(func() { hubOut = osStdout() })
	return &out
}

// Ask item 8: when a clone fails on sign-in, ctx names the host and says git's own sign-in for it is missing.
func TestHubAddNamesTheHostGitHasNoSignInFor(t *testing.T) {
	cases := []struct{ addr, refusal, want, never string }{
		{"https://github.com/acme/shared-notes.git", refusedHTTPSGitHub, "git's own sign-in for github.com is missing", "offline"},
		{"git@gitlab.com:acme/shared-notes.git", refusedSSHGitLab, "git's own sign-in for gitlab.com is missing", "offline"},
		{"ssh://git@gitlab.com:22/acme/shared-notes.git", refusedSSHGitLab, "git's own sign-in for gitlab.com is missing", "offline"},
		// A host that cannot be reached is not a sign-in problem.
		{"https://no-such-host.invalid/team/notes.git", unresolvedHost, "(offline)", "sign-in"},
	}
	for _, c := range cases {
		syncHome(t)
		refusingGit(t, "clone", c.refusal)
		err := hubCommand([]string{"add", c.addr, "--editable"})
		if err == nil || !strings.Contains(err.Error(), c.want) || strings.Contains(err.Error(), c.never) {
			t.Fatalf("%s: %v", c.addr, err)
		}
		if !strings.Contains(err.Error(), c.addr) {
			t.Fatalf("%s: the message does not name the address: %v", c.addr, err)
		}
		if hs, _ := loadHubs(); len(hs) != 0 {
			t.Fatalf("%s: a refused hub was registered: %+v", c.addr, hs[0])
		}
		if ents, _ := os.ReadDir(hubsDir()); len(ents) != 0 {
			t.Fatalf("%s: a refused clone left %s", c.addr, ents[0].Name())
		}
	}
}

// Ask item 8, for a fetch: a hub whose fetch git refused is named with its host under ctx hub list.
func TestHubListNamesTheHostOfARefusedFetch(t *testing.T) {
	url, _ := gitOrigin(t, map[string]string{"a.md": "# A\nText.\n"})
	at := filepath.Join(t.TempDir(), "shared-notes")
	if out, err := exec.Command("git", "clone", "-q", url, at).CombinedOutput(); err != nil {
		t.Fatalf("clone: %v %s", err, out)
	}
	syncHome(t, &Hub{Name: "shared", Git: "https://gitlab.com/acme/shared-notes.git", Path: at, Format: "plain"})
	refusingGit(t, "fetch", refusedHTTPSGitLab)
	if _, err := syncHubs(syncOpts{Fetch: true}); err != nil {
		t.Fatal(err)
	}
	out := captureHubOut(t)
	if err := hubCommand([]string{"list"}); err != nil {
		t.Fatal(err)
	}
	want := "⚠ hub shared (https://gitlab.com/acme/shared-notes.git) was not fetched: git's own sign-in for gitlab.com is missing"
	if !strings.Contains(out.String(), want) {
		t.Fatalf("hub list after a refused fetch:\n%s", out.String())
	}
}

// Ask item 6: the plugin's mod adds the shared hub's address at every session start, so adding a repository
// that is registered leaves the registry as the person has it, whichever address form names it.
func TestHubAddOfARegisteredRepositoryAddsNothing(t *testing.T) {
	url, _ := gitOrigin(t, map[string]string{"HUB.md": "---\nhub: kb\naudience: llm\ndescription: Platform KB\n---\n# KB\n", "a.md": "# A\nText.\n"})
	syncHome(t)
	out := captureHubOut(t)
	if err := hubCommand([]string{"add", url, "--name", "kb"}); err != nil {
		t.Fatal(err)
	}
	before := mustRead(t, hubsPath())
	for _, again := range []string{url, strings.TrimSuffix(url, ".git") + "/"} {
		out.Reset()
		if err := hubCommand([]string{"add", again, "--editable"}); err != nil {
			t.Fatalf("%s: %v", again, err)
		}
		if !strings.Contains(out.String(), "hub kb already reads "+url) {
			t.Fatalf("%s: %s", again, out.String())
		}
	}
	if !bytes.Equal(mustRead(t, hubsPath()), before) {
		t.Fatalf("the registry changed:\n%s", mustRead(t, hubsPath()))
	}
	// Added without a name, the address would have been cloned as "origin", after its last part.
	if dirExists(filepath.Join(hubsDir(), "origin")) {
		t.Fatal("a second clone was made")
	}

	// A team hub registered by its ssh address, then named by its https address: no clone is tried, which
	// the refusing git would fail.
	syncHome(t, &Hub{Name: "team", Git: "git@github.com:acme/shared-notes.git", Mode: "editable", Format: "builtin:ctx-agent"})
	before = mustRead(t, hubsPath())
	refusingGit(t, "clone", refusedHTTPSGitHub)
	out.Reset()
	if err := hubCommand([]string{"add", "https://github.com/acme/shared-notes", "--editable"}); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(out.String(), "hub team already reads git@github.com:acme/shared-notes.git") || !bytes.Equal(mustRead(t, hubsPath()), before) {
		t.Fatalf("%s\n%s", out.String(), mustRead(t, hubsPath()))
	}
}

// Ask item 6: two sessions that start together each add the shared hub. The second waits for the first
// instead of cloning into the same folder, and says so when the wait runs out.
func TestHubAddWaitsForAnotherAdd(t *testing.T) {
	url, _ := gitOrigin(t, map[string]string{"a.md": "# A\nText.\n"})
	syncHome(t)
	captureHubOut(t)
	lock := filepath.Join(localCtxDir(), ".hub-add.lock")
	// The test's parent process is alive, as another running ctx would be.
	os.WriteFile(lock, []byte(fmt.Sprintf("%d\n", os.Getppid())), 0o644)
	old := hubAddWait
	hubAddWait = 300 * time.Millisecond
	defer func() { hubAddWait = old }()
	if err := hubCommand([]string{"add", url, "--name", "shared"}); err == nil || !strings.Contains(err.Error(), "another ctx hub add is running") {
		t.Fatalf("add under a held lock: %v", err)
	}
	if hs, _ := loadHubs(); len(hs) != 0 || dirExists(filepath.Join(hubsDir(), "shared")) {
		t.Fatal("an add that did not get its turn registered or cloned a hub")
	}
	os.Remove(lock)
	if err := hubCommand([]string{"add", url, "--name", "shared"}); err != nil {
		t.Fatalf("add once the other finished: %v", err)
	}
	if !indexKeys(t)["shared:a.md"] {
		t.Fatal("the hub added after the wait is not indexed")
	}
}

// Ask item 5: a registry already on the computer is left untouched, so a setup with a team hub keeps it and
// gains none of the first-run hubs.
func TestExistingRegistryIsLeftAsItIs(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	registry := "# my hubs\ndefault_hub: team\nhubs:\n  team:\n    git: git@gitlab.example.com:acme/notes.git\n    mode: editable\n    format: builtin:ctx-agent\n  vault:\n    path: ~/vault\n    format: plain\n"
	writeFile(t, hubsPath(), registry)
	out := captureHubOut(t)
	if err := hubCommand([]string{"list"}); err != nil {
		t.Fatal(err)
	}
	hs, err := loadHubs()
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, h := range hs {
		names = append(names, h.Name)
	}
	if got := strings.Join(names, ","); got != "team,vault" {
		t.Fatalf("hubs: %s", got)
	}
	if !strings.Contains(out.String(), "git@gitlab.example.com:acme/notes.git") {
		t.Fatalf("the team hub is not listed:\n%s", out.String())
	}
	if got := string(mustRead(t, hubsPath())); got != registry {
		t.Fatalf("the registry was rewritten:\n%s", got)
	}
}

// Ask item 7: ctx new writes no owner and no repository of anyone's, so a new entry starts with both empty.
func TestNewEntryNamesNoOwnerOrRepository(t *testing.T) {
	p, err := newEntry(t.TempDir(), "gotcha", "Retries double-charge")
	if err != nil {
		t.Fatal(err)
	}
	front := strings.SplitN(string(mustRead(t, p)), "---\n", 3)
	if len(front) != 3 {
		t.Fatalf("no front matter:\n%s", mustRead(t, p))
	}
	var meta struct {
		Owners    []string `yaml:"owners"`
		AppliesTo []string `yaml:"applies_to"`
	}
	if err := yaml.Unmarshal([]byte(front[1]), &meta); err != nil {
		t.Fatal(err)
	}
	if meta.Owners == nil || meta.AppliesTo == nil || len(meta.Owners) != 0 || len(meta.AppliesTo) != 0 {
		t.Fatalf("owners %v applies_to %v:\n%s", meta.Owners, meta.AppliesTo, front[1])
	}
}
