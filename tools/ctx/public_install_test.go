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
	// An https address that carries a user name: git has the name and misses the password.
	refusedHTTPSWithName = "fatal: could not read Password for 'https://name@gitlab.com': terminal prompts disabled"
	refusedSSHGitLab     = "git@gitlab.com: Permission denied (publickey).\nfatal: Could not read from remote repository.\n\nPlease make sure you have the correct access rights\nand the repository exists."
	// A first ssh connection in batch mode, which cannot ask whether to trust the host's key.
	unknownHostKey = "Host key verification failed.\nfatal: Could not read from remote repository.\n\nPlease make sure you have the correct access rights\nand the repository exists."
	unresolvedHost = "fatal: unable to access 'https://no-such-host.invalid/team/notes.git/': Could not resolve host: no-such-host.invalid"
	// A fetch of a branch the repository no longer has, read from a local repository.
	branchGone = "fatal: couldn't find remote ref main"
)

// What GitLab answers a person who is signed in and has no access to the project: the remote line is the text
// GitLab documents, and the fatal line is what git printed for a host that answered "not found".
const refusedNoAccessGitLab = "remote: The project you were looking for could not be found or you don't have permission to view it.\nfatal: repository 'https://gitlab.com/acme/shared-notes.git/' not found"

// refusingGit puts a git stand-in first on the PATH. It answers the named subcommand with a host's refusal
// and git's status 128, and hands every other call to the real git.
func refusingGit(t *testing.T, subcommand, refusal string) {
	t.Helper()
	// A second stand-in in one test would find the first on the PATH and hand its calls to it for ever.
	real := os.Getenv("REAL_GIT")
	if real == "" {
		var err error
		if real, err = exec.LookPath("git"); err != nil {
			t.Fatal(err)
		}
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

// When a clone is refused, ctx says why in words the person can act on: the host git has no sign-in for, or
// the host whose key ssh did not accept. The address is shown without the sign-in it may carry.
func TestHubAddSaysWhyTheCloneWasRefused(t *testing.T) {
	const signIn = "git's own sign-in for gitlab.com is missing"
	cases := []struct{ addr, shown, refusal, want, never string }{
		{"https://github.com/acme/shared-notes.git", "https://github.com/acme/shared-notes.git", refusedHTTPSGitHub, "git's own sign-in for github.com is missing", "offline"},
		{"git@gitlab.com:acme/shared-notes.git", "git@gitlab.com:acme/shared-notes.git", refusedSSHGitLab, signIn, "offline"},
		{"ssh://git@gitlab.com:22/acme/shared-notes.git", "ssh://git@gitlab.com:22/acme/shared-notes.git", refusedSSHGitLab, signIn, "offline"},
		{"https://name@gitlab.com/acme/shared-notes.git", "https://gitlab.com/acme/shared-notes.git", refusedHTTPSWithName, signIn, "offline"},
		{"https://gitlab.com/acme/shared-notes.git", "https://gitlab.com/acme/shared-notes.git", refusedNoAccessGitLab, signIn, "offline"},
		{"git@gitlab.com:acme/shared-notes.git", "git ls-remote git@gitlab.com:acme/shared-notes.git", unknownHostKey, "ssh did not accept the host key of gitlab.com", "offline"},
		// A host that cannot be reached is not a sign-in problem.
		{"https://no-such-host.invalid/team/notes.git", "https://no-such-host.invalid/team/notes.git", unresolvedHost, "(offline)", "sign-in"},
	}
	for _, c := range cases {
		syncHome(t)
		refusingGit(t, "clone", c.refusal)
		err := hubCommand([]string{"add", c.addr, "--editable"})
		if err == nil || !strings.Contains(err.Error(), c.want) || strings.Contains(err.Error(), c.never) {
			t.Fatalf("%s: %v", c.addr, err)
		}
		if !strings.Contains(err.Error(), c.shown) || strings.Contains(err.Error(), "name@") {
			t.Fatalf("%s: the message does not show %s: %v", c.addr, c.shown, err)
		}
		if hs, _ := loadHubs(); len(hs) != 0 {
			t.Fatalf("%s: a refused hub was registered: %+v", c.addr, hs[0])
		}
		if ents, _ := os.ReadDir(hubsDir()); len(ents) != 0 {
			t.Fatalf("%s: a refused clone left %s", c.addr, ents[0].Name())
		}
	}
}

// A hub whose fetch was refused is named under ctx hub list with the reason, as a clone is.
func TestHubListSaysWhyAFetchWasRefused(t *testing.T) {
	cases := []struct{ refusal, want string }{
		{refusedHTTPSGitLab, "git's own sign-in for gitlab.com is missing"},
		{unknownHostKey, "ssh did not accept the host key of gitlab.com"},
		{branchGone, "it has no branch main"},
	}
	for _, c := range cases {
		url, _ := gitOrigin(t, map[string]string{"a.md": "# A\nText.\n"})
		at := filepath.Join(t.TempDir(), "shared-notes")
		if out, err := exec.Command("git", "clone", "-q", url, at).CombinedOutput(); err != nil {
			t.Fatalf("clone: %v %s", err, out)
		}
		syncHome(t, &Hub{Name: "shared", Git: "https://gitlab.com/acme/shared-notes.git", Path: at, Format: "plain"})
		refusingGit(t, "fetch", c.refusal)
		if _, err := syncHubs(syncOpts{Fetch: true}); err != nil {
			t.Fatal(err)
		}
		out := captureHubOut(t)
		if err := hubCommand([]string{"list"}); err != nil {
			t.Fatal(err)
		}
		want := "⚠ hub shared (https://gitlab.com/acme/shared-notes.git) was not fetched: " + c.want
		if !strings.Contains(out.String(), want) {
			t.Fatalf("hub list after a refused fetch, want %q:\n%s", want, out.String())
		}
	}
}

// A deploy token is part of the address GitLab documents for it. ctx keeps the address as given and shows
// it, in every message and in the list, without the sign-in.
func TestATokenInAnAddressIsNeverShown(t *testing.T) {
	const addr, shown = "https://deploy:s3cret-token@gitlab.com/acme/shared-notes.git", "https://gitlab.com/acme/shared-notes.git"
	url, _ := gitOrigin(t, map[string]string{"a.md": "# A\nText.\n"})
	syncHome(t, &Hub{Name: "shared", Git: addr, Format: "plain"})
	if out, err := exec.Command("git", "clone", "-q", url, filepath.Join(hubsDir(), "shared")).CombinedOutput(); err != nil {
		t.Fatalf("clone: %v %s", err, out)
	}
	refusingGit(t, "fetch", refusedNoAccessGitLab)
	if _, err := syncHubs(syncOpts{Fetch: true}); err != nil {
		t.Fatal(err)
	}
	// The list shows the address in its SOURCE column and in the warning for the refused fetch; a second add
	// answers that the hub is registered.
	out := captureHubOut(t)
	if err := hubCommand([]string{"list"}); err != nil {
		t.Fatal(err)
	}
	if err := hubCommand([]string{"add", addr}); err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{"shared  " + shown + "  read-only", "shared (" + shown + ") was not fetched", "hub shared already reads " + shown} {
		if !strings.Contains(out.String(), want) {
			t.Fatalf("want %q in:\n%s", want, out.String())
		}
	}
	if strings.Contains(out.String(), "s3cret-token") {
		t.Fatalf("the token is shown:\n%s", out.String())
	}
	if hs, _ := loadHubs(); len(hs) != 1 || hs[0].Git != addr {
		t.Fatal("the registry no longer holds the address as given")
	}

	// A refused clone, for the address with a name and a token and for the one whose name is the token.
	for _, a := range []string{addr, "https://s3cret-token@gitlab.com/acme/shared-notes.git"} {
		syncHome(t)
		refusingGit(t, "clone", refusedNoAccessGitLab)
		err := hubCommand([]string{"add", a, "--editable"})
		if err == nil || !strings.Contains(err.Error(), shown) || strings.Contains(err.Error(), "s3cret-token") {
			t.Fatalf("%s: a refused add: %v", a, err)
		}
	}
}

// A shared repository whose branch is not main: the plugin's setting carries only an address, so ctx says
// which branch is missing and names the command that joins it, and a later add by address alone, as the
// plugin's mod runs at each session start, finds the hub registered.
func TestHubAddOfARepositoryWithoutTheBranchNamesTheFlag(t *testing.T) {
	url, work := gitOrigin(t, map[string]string{"a.md": "# A\nText.\n"})
	bare := strings.TrimPrefix(url, "file://")
	gitIn(t, work, "push", "-q", "origin", "main:master")
	gitIn(t, bare, "symbolic-ref", "HEAD", "refs/heads/master")
	gitIn(t, bare, "branch", "-q", "-D", "main")
	syncHome(t)
	out := captureHubOut(t)
	err := hubCommand([]string{"add", url, "--name", "shared", "--editable"})
	want := "could not clone " + url + ": it has no branch main\nName the branch it has: ctx hub add " + url + " --branch <name> --editable"
	if err == nil || err.Error() != want {
		t.Fatalf("add without the branch:\n%v\nwant:\n%s", err, want)
	}
	if hs, _ := loadHubs(); len(hs) != 0 || dirExists(filepath.Join(hubsDir(), "shared")) {
		t.Fatal("a hub that could not be cloned was registered or left a folder")
	}
	if err := hubCommand([]string{"add", url, "--name", "shared", "--branch", "master", "--editable"}); err != nil {
		t.Fatalf("add with the branch: %v", err)
	}
	if !indexKeys(t)["shared:a.md"] {
		t.Fatal("the hub added with its branch is not indexed")
	}
	before := mustRead(t, hubsPath())
	out.Reset()
	if err := hubCommand([]string{"add", url, "--editable"}); err != nil {
		t.Fatalf("add by address alone: %v", err)
	}
	if !strings.Contains(out.String(), "hub shared already reads "+url) || !bytes.Equal(mustRead(t, hubsPath()), before) {
		t.Fatalf("%s\n%s", out.String(), mustRead(t, hubsPath()))
	}
}

// TestHelperHubAdd is not a test: the cut-off test runs this test binary as a ctx that adds a hub.
func TestHelperHubAdd(t *testing.T) {
	if addr := os.Getenv("CTX_HELPER_HUB_ADD"); addr != "" {
		hubCommand([]string{"add", addr, "--name", "shared"})
	}
}

// The plugin's mod ends a join at its time limit, which can stop ctx in the middle of a clone. What git had
// written by then must not pass for the hub's clone: the next add clones afresh. What the cut-off clone left
// stays while a git that outlived its ctx could still write there, and goes at a later fetch of the hub.
func TestHubAddAfterACloneThatWasCutOff(t *testing.T) {
	url, _ := gitOrigin(t, map[string]string{"a.md": "# A\nText.\n"})
	syncHome(t)
	captureHubOut(t)
	realGit, err := exec.LookPath("git")
	if err != nil {
		t.Fatal(err)
	}
	// A git whose clone writes the start of a repository and then goes on for as long as its ctx lives.
	dir, path := t.TempDir(), os.Getenv("PATH")
	started := filepath.Join(dir, "started")
	script := "#!/bin/sh\nfor a in \"$@\"; do dest=\"$a\"; done\ncase \" $* \" in *\" clone \"*)\n  mkdir -p \"$dest/.git\" && : > \"$dest/.git/HEAD\" && : > \"$STARTED\"\n  while kill -0 $PPID 2>/dev/null; do sleep 0.1; done\n  exit 1;;\nesac\nexec \"$REAL_GIT\" \"$@\"\n"
	if err := os.WriteFile(filepath.Join(dir, "git"), []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	ctx := exec.Command(os.Args[0], "-test.run=TestHelperHubAdd")
	ctx.Env = append(os.Environ(), "CTX_HELPER_HUB_ADD="+url, "STARTED="+started, "REAL_GIT="+realGit, "PATH="+dir+string(os.PathListSeparator)+path)
	if err := ctx.Start(); err != nil {
		t.Fatal(err)
	}
	for deadline := time.Now().Add(30 * time.Second); !fileExists(started); time.Sleep(20 * time.Millisecond) {
		if time.Now().After(deadline) {
			ctx.Process.Kill()
			t.Fatal("the clone never started")
		}
	}
	ctx.Process.Kill()
	ctx.Wait()

	hub := filepath.Join(hubsDir(), "shared")
	if isClone(hub) {
		t.Fatalf("the cut-off clone passes for the hub's clone at %s", hub)
	}
	left, _ := filepath.Glob(filepath.Join(hubsDir(), ".shared.clone-*"))
	if len(left) != 1 {
		t.Fatalf("the cut-off clone was expected beside the hub's folder: %v", left)
	}
	if err := hubCommand([]string{"add", url, "--name", "shared"}); err != nil {
		t.Fatalf("add after the cut-off: %v", err)
	}
	if !indexKeys(t)["shared:a.md"] {
		t.Fatal("the hub added after the cut-off is not indexed")
	}
	if !dirExists(left[0]) {
		t.Fatal("what the cut-off clone left went while a git could still write there")
	}
	old := time.Now().Add(-2 * time.Hour)
	os.Chtimes(left[0], old, old)
	if _, err := syncHubs(syncOpts{Fetch: true}); err != nil {
		t.Fatal(err)
	}
	if dirExists(left[0]) {
		t.Fatalf("what the cut-off clone left is still there after a later fetch: %s", left[0])
	}
}

// The plugin's mod adds the shared hub's address at every session start, so adding a repository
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

// Two sessions that start together each add the shared hub. The second waits for the first instead of
// reading the registry beside it, and says so when the wait runs out.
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

// A registry already on the computer is left untouched, so a setup with a team hub keeps it and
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

// ctx new writes no owner and no repository of anyone's, so a new entry starts with both empty.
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
