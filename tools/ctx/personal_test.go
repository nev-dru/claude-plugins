package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// makeRepo creates a git repo with an optional origin remote and README.
func makeRepo(t *testing.T, dir, remote, readme string) {
	t.Helper()
	os.MkdirAll(dir, 0o755)
	run := func(args ...string) {
		cmd := exec.Command("git", append([]string{"-C", dir}, args...)...)
		cmd.Env = append(os.Environ(), "GIT_AUTHOR_NAME=t", "GIT_AUTHOR_EMAIL=t@t", "GIT_COMMITTER_NAME=t", "GIT_COMMITTER_EMAIL=t@t")
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("git %v: %v %s", args, err, out)
		}
	}
	run("init", "-q")
	if readme != "" {
		os.WriteFile(filepath.Join(dir, "README.md"), []byte(readme), 0o644)
		run("add", ".")
		run("commit", "-q", "-m", "init")
	}
	if remote != "" {
		run("remote", "add", "origin", remote)
	}
}

func personalHome(t *testing.T) (home, root string) {
	home = t.TempDir()
	t.Setenv("HOME", home)
	root = filepath.Join(home, "code")
	return
}

func TestScanFindsReposAndSkipsVendored(t *testing.T) {
	_, root := personalHome(t)
	makeRepo(t, filepath.Join(root, "alpha"), "git@github.com:me/alpha.git", "# Alpha\n\nAlpha turns telemetry into reports. More text.\n")
	makeRepo(t, filepath.Join(root, "group", "beta"), "", "")
	makeRepo(t, filepath.Join(root, "alpha", "node_modules", "dep"), "https://github.com/x/dep.git", "")
	repos := scanRepos([]string{root})
	names := map[string]repoInfo{}
	for _, r := range repos {
		names[filepath.Base(r.Path)] = r
	}
	if len(repos) != 2 || names["alpha"].Remote != "git@github.com:me/alpha.git" || names["beta"].Remote != "" {
		t.Fatalf("repos: %+v", repos)
	}
	if names["alpha"].Summary != "Alpha turns telemetry into reports." {
		t.Fatalf("summary: %q", names["alpha"].Summary)
	}
}

func TestProjectFileCarriesPathRemoteAndMemoryPointers(t *testing.T) {
	home, root := personalHome(t)
	repo := filepath.Join(root, "alpha")
	makeRepo(t, repo, "git@github.com:me/alpha.git", "# Alpha\n\nAlpha turns telemetry into reports.\n")
	mem := filepath.Join(home, ".claude", "projects", slugRe.ReplaceAllString(repo, "-"), "memory")
	os.MkdirAll(mem, 0o755)
	os.WriteFile(filepath.Join(mem, "MEMORY.md"), []byte("- [Keychain under cron](keychain.md) — scheduler cannot read the login keychain\n"), 0o644)
	r := scanRepos([]string{root})[0]
	text := projectFile(r, map[string]string{"github.com/me/alpha": "01HUBPROJECT0000000000000A"})
	for _, want := range []string{"kind: project", "path: '" + repo + "'", "remote: 'git@github.com:me/alpha.git'", "hub_id: 01HUBPROJECT0000000000000A",
		"memory_dir: '" + mem + "'", "Keychain under cron", filepath.Join(mem, "keychain.md")} {
		if !strings.Contains(text, want) {
			t.Fatalf("missing %q in:\n%s", want, text)
		}
	}
}

func TestRefreshWritesProjectsOnceAndSkipsUnchanged(t *testing.T) {
	home, root := personalHome(t)
	makeRepo(t, filepath.Join(root, "alpha"), "", "# Alpha\n\nOne line.\n")
	saveConfig(config{CodeRoots: []string{root}})
	t.Setenv("CTX_VEX_BIN", "/nonexistent-vex") // indexing is skipped when vex is missing
	n1, err := writeProjectFiles(localDir())
	if err != nil || n1 != 1 {
		t.Fatalf("first refresh wrote %d (%v)", n1, err)
	}
	n2, _ := writeProjectFiles(localDir())
	if n2 != 0 {
		t.Fatalf("unchanged repo rewritten (%d)", n2)
	}
	files, _ := filepath.Glob(filepath.Join(home, ".config", "ctx", "local", "projects", "*.md"))
	if len(files) != 1 {
		t.Fatalf("project files: %v", files)
	}
}

func TestRefreshLockPreventsConcurrentRuns(t *testing.T) {
	personalHome(t)
	unlock, ok := lockFile(filepath.Join(localDir(), ".refresh.lock"))
	if !ok {
		t.Fatal("first lock must succeed")
	}
	if _, ok2 := lockFile(filepath.Join(localDir(), ".refresh.lock")); ok2 {
		t.Fatal("second lock must fail while the first is held")
	}
	unlock()
	if u, ok3 := lockFile(filepath.Join(localDir(), ".refresh.lock")); !ok3 {
		t.Fatal("lock must be free after unlock")
	} else {
		u()
	}
}

func TestNewLocalWritesUnderPersonalEntries(t *testing.T) {
	home, _ := personalHome(t)
	p, err := newLocalEntry("preference", "Weekends are for trail running")
	if err != nil || !strings.HasPrefix(p, filepath.Join(home, ".config", "ctx", "local", "entries")) {
		t.Fatalf("path %q err %v", p, err)
	}
	b, _ := os.ReadFile(p)
	if !strings.Contains(string(b), "tier: personal") || !strings.Contains(string(b), "kind: preference") {
		t.Fatalf("entry:\n%s", b)
	}
}

func TestNormalizeRemote(t *testing.T) {
	for in, want := range map[string]string{
		"git@github.com:me/alpha.git":         "github.com/me/alpha",
		"https://github.com/me/alpha.git":     "github.com/me/alpha",
		"https://github.com/me/beta":          "github.com/me/beta",
		"git@gitlab.example.com:team/app.git": "gitlab.example.com/team/app",
	} {
		if got := normalizeRemote(in); got != want {
			t.Errorf("normalizeRemote(%q) = %q, want %q", in, got, want)
		}
	}
}

// Sessions often run in a repo's parent or a subfolder; their memory belongs to the repo too, but a code
// root (which holds many repos) never lends its memory to every repo under it.
func TestMemoryDirsIncludeParentAndSubfolders(t *testing.T) {
	home, root := personalHome(t)
	repo := filepath.Join(root, "team", "billing-app")
	mk := func(p string) string {
		d := filepath.Join(home, ".claude", "projects", slugRe.ReplaceAllString(p, "-"), "memory")
		os.MkdirAll(d, 0o755)
		os.WriteFile(filepath.Join(d, "MEMORY.md"), []byte("- [x](x.md) — y\n"), 0o644)
		return d
	}
	parent := mk(filepath.Join(root, "team"))
	os.MkdirAll(filepath.Join(repo, "web"), 0o755) // a real subfolder (memory from sessions started there)
	sub := mk(filepath.Join(repo, "web"))
	own := mk(repo)
	rootMem := mk(root)
	got := strings.Join(claudeMemoryDirs(repo, []string{root}), "\n")
	for _, want := range []string{own, parent, sub} {
		if !strings.Contains(got, want) {
			t.Fatalf("missing %s in\n%s", want, got)
		}
	}
	if strings.Contains(got, rootMem) {
		t.Fatalf("a code root's memory must not be claimed:\n%s", got)
	}
}
