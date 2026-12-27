package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestVerifyRefusesMismatch(t *testing.T) {
	out, _ := buildFixture(t)
	dir := filepath.Dir(out)
	os.WriteFile(out, append(mustRead(t, out), ' '), 0o644) // corrupt the file after the manifest was written
	_, err := verify(dir)
	if err == nil || !strings.Contains(err.Error(), "manifest hash") || !strings.Contains(err.Error(), "file hash") {
		t.Fatalf("expected refusal naming both hashes, got %v", err)
	}
}

func TestVerifyAcceptsIntactIndex(t *testing.T) {
	out, _ := buildFixture(t)
	m, err := verify(filepath.Dir(out))
	if err != nil || m.Shards[0].DocCount != 4 {
		t.Fatalf("verify: %v %+v", err, m)
	}
}

func TestSyncLeavesForeignFiles(t *testing.T) {
	out, _ := buildFixture(t)
	db, _ := OpenIndex(out)
	defer db.Close()
	cwd := t.TempDir()
	os.MkdirAll(filepath.Join(cwd, "docs", "ctx"), 0o755)
	os.MkdirAll(filepath.Join(cwd, ".claude", "rules"), 0o755)
	os.WriteFile(filepath.Join(cwd, "docs", "ctx", "notes.md"), []byte("mine"), 0o644)
	os.WriteFile(filepath.Join(cwd, ".claude", "rules", "team.md"), []byte("mine"), 0o644)
	os.WriteFile(filepath.Join(cwd, ".claude", "rules", "ctx-stale.md"), []byte("old"), 0o644)
	written, err := writeViews(db, "rumbaw", cwd)
	if err != nil {
		t.Fatal(err)
	}
	if len(written) != 2 || written[0] != ".claude/rules/ctx-payments-api.md" || written[1] != "docs/ctx/INDEX.md" {
		t.Fatalf("written: %v", written)
	}
	for _, keep := range []string{"docs/ctx/notes.md", ".claude/rules/team.md"} {
		if b, _ := os.ReadFile(filepath.Join(cwd, keep)); string(b) != "mine" {
			t.Fatalf("%s was touched", keep)
		}
	}
	if _, err := os.Stat(filepath.Join(cwd, ".claude", "rules", "ctx-stale.md")); err == nil {
		t.Fatal("stale ctx-* rule should be removed")
	}
}

func mustRead(t *testing.T, p string) []byte {
	b, err := os.ReadFile(p)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

// Only the two generated shapes may be written, and never outside cwd: a view path cannot traverse, and a
// path that merely contains a generated one is refused.
func TestAllowedViewPaths(t *testing.T) {
	ok := []string{"docs/ctx/INDEX.md", ".claude/rules/ctx-core.md", ".claude/rules/ctx-payments-api.md"}
	bad := []string{"../escape.md", "/etc/passwd", "docs/ctx/../../x.md", "myxrepo/docs/ctx/INDEX.md", ".claude/rules/team.md", "README.md", ".claude/rules/ctx-.md"}
	for _, p := range ok {
		if !allowedView(p) {
			t.Errorf("allowedView(%q) = false, want true", p)
		}
	}
	for _, p := range bad {
		if allowedView(p) {
			t.Errorf("allowedView(%q) = true, want false", p)
		}
	}
}

// A bad download must never replace a good index: stage, verify, then promote.
func TestInstallVerifiedKeepsOldIndexWhenNewIsBad(t *testing.T) {
	good, _ := buildFixture(t)
	dir := filepath.Dir(good)
	before := mustRead(t, filepath.Join(dir, "manifest.json"))
	staged, _ := buildFixture(t)
	tmp := filepath.Dir(staged)
	os.WriteFile(staged, append(mustRead(t, staged), ' '), 0o644) // corrupt the staged index
	if _, err := installVerified(tmp, dir); err == nil {
		t.Fatal("corrupt staged index must be refused")
	}
	if string(mustRead(t, filepath.Join(dir, "manifest.json"))) != string(before) {
		t.Fatal("old manifest was replaced")
	}
	if _, err := verify(dir); err != nil {
		t.Fatalf("old index no longer verifies: %v", err)
	}
	fresh, _ := buildFixture(t)
	if m, err := installVerified(filepath.Dir(fresh), dir); err != nil || m == nil {
		t.Fatalf("good staged index should install: %v", err)
	}
	if _, err := verify(dir); err != nil {
		t.Fatalf("installed index does not verify: %v", err)
	}
}

var gitIdentity = []string{"GIT_AUTHOR_NAME=t", "GIT_AUTHOR_EMAIL=t@t", "GIT_COMMITTER_NAME=t", "GIT_COMMITTER_EMAIL=t@t"}

func gitIn(t *testing.T, dir string, args ...string) {
	t.Helper()
	cmd := exec.Command("git", append([]string{"-C", dir}, args...)...)
	cmd.Env = append(os.Environ(), gitIdentity...)
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("git %v: %v %s", args, err, out)
	}
}

// gitOrigin makes a bare repo whose main branch holds files, and a work clone that pushes to it.
func gitOrigin(t *testing.T, files map[string]string) (url, work string) {
	t.Helper()
	base := t.TempDir()
	bare, work := filepath.Join(base, "origin.git"), filepath.Join(base, "work")
	os.MkdirAll(bare, 0o755)
	gitIn(t, bare, "init", "-q", "--bare", "-b", "main")
	os.MkdirAll(work, 0o755)
	gitIn(t, work, "init", "-q", "-b", "main")
	for p, c := range files {
		writeFile(t, filepath.Join(work, p), c)
	}
	gitIn(t, work, "add", ".")
	gitIn(t, work, "commit", "-q", "-m", "init")
	gitIn(t, work, "remote", "add", "origin", bare)
	gitIn(t, work, "push", "-q", "origin", "main")
	return "file://" + bare, work
}

func pushFile(t *testing.T, work, path, content string) {
	writeFile(t, filepath.Join(work, path), content)
	gitIn(t, work, "add", ".")
	gitIn(t, work, "commit", "-q", "-m", "add "+path)
	gitIn(t, work, "push", "-q", "origin", "main")
}

// syncHome points HOME at a temp dir and writes a registry holding exactly these hubs.
func syncHome(t *testing.T, hubs ...*Hub) string {
	home := t.TempDir()
	t.Setenv("HOME", home)
	if err := saveHubs(hubs); err != nil {
		t.Fatal(err)
	}
	return home
}

func indexKeys(t *testing.T) map[string]bool {
	db, err := OpenIndex(filepath.Join(indexDir(), "index.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	out := map[string]bool{}
	rows, _ := db.Query(`SELECT key FROM entries`)
	for rows.Next() {
		var k string
		rows.Scan(&k)
		out[k] = true
	}
	rows.Close()
	return out
}

func hubStateOf(t *testing.T, name string) string {
	db, err := OpenIndex(filepath.Join(indexDir(), "index.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var s string
	db.QueryRow(`SELECT state FROM hubs WHERE name=?`, name).Scan(&s)
	return s
}

func TestSyncClonesFetchesAndIndexesGitHubs(t *testing.T) {
	url, work := gitOrigin(t, map[string]string{"notes/a.md": "# Alpha\nFirst note.\n"})
	syncHome(t, &Hub{Name: "proj", Git: url, Format: "plain"})
	if _, err := syncHubs(syncOpts{Fetch: true}); err != nil {
		t.Fatal(err)
	}
	if !indexKeys(t)["proj:notes/a.md"] || !isClone(filepath.Join(hubsDir(), "proj")) {
		t.Fatalf("clone and index: %v", indexKeys(t))
	}
	m1, _ := verify(indexDir())
	pushFile(t, work, "notes/b.md", "# Beta\nSecond.\n")
	if _, err := syncHubs(syncOpts{Fetch: true}); err != nil {
		t.Fatal(err)
	}
	m2, _ := verify(indexDir())
	if !indexKeys(t)["proj:notes/b.md"] || m1.BuildID == m2.BuildID || hubStateOf(t, "proj") != "ok" {
		t.Fatalf("a new commit must be fetched and indexed: %v", indexKeys(t))
	}
}

func TestCacheFromOlderReaderIsIgnored(t *testing.T) {
	syncHome(t)
	writeFile(t, cachePath("vault"), `{"fingerprint":"fp","result":{"notes":[]}}`)
	if loadCache("vault") != nil {
		t.Fatal("a cache written by an older reader must be re-read")
	}
	saveCache("vault", notesCache{Fingerprint: "fp"})
	if c := loadCache("vault"); c == nil || c.Reader != readerVersion {
		t.Fatalf("%+v", c)
	}
}

func TestCheckRebuildsOnlyWhenSomethingChanged(t *testing.T) {
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, "a.md"), "# A\n")
	syncHome(t, &Hub{Name: "notes", Path: dir, Format: "plain"})
	m1, err := syncHubs(syncOpts{})
	if err != nil {
		t.Fatal(err)
	}
	if m2, _ := syncHubs(syncOpts{}); m2.BuildID != m1.BuildID {
		t.Fatal("no change keeps the build id")
	}
	writeFile(t, filepath.Join(dir, "b.md"), "# B\n")
	if m3, _ := syncHubs(syncOpts{}); m3.BuildID == m1.BuildID || !indexKeys(t)["notes:b.md"] {
		t.Fatal("a new file is picked up without a fetch")
	}
}

func TestSyncKeepsLastNotesWhenOffline(t *testing.T) {
	url, _ := gitOrigin(t, map[string]string{"a.md": "# A\n"})
	syncHome(t, &Hub{Name: "proj", Git: url, Format: "plain"})
	syncHubs(syncOpts{Fetch: true})
	os.RemoveAll(strings.TrimPrefix(url, "file://"))
	if _, err := syncHubs(syncOpts{Fetch: true}); err != nil {
		t.Fatal(err)
	}
	if hubStateOf(t, "proj") != "offline" || !indexKeys(t)["proj:a.md"] {
		t.Fatalf("state %s keys %v", hubStateOf(t, "proj"), indexKeys(t))
	}
	if gitFailure("remote: Repository not found.") != "auth" || gitFailure("fatal: unable to access: Could not resolve host") != "offline" {
		t.Fatal("auth vs offline")
	}
}

func TestSyncLeavesDirtyAndDivergedHubsAlone(t *testing.T) {
	url, work := gitOrigin(t, map[string]string{"a.md": "# A\n"})
	at := filepath.Join(t.TempDir(), "proj")
	syncHome(t, &Hub{Name: "proj", Git: url, Path: at, Mode: "editable", Format: "plain"})
	syncHubs(syncOpts{Fetch: true})
	writeFile(t, filepath.Join(at, "draft.md"), "# Draft\nunsaved\n")
	syncHubs(syncOpts{Fetch: true})
	if hubStateOf(t, "proj") != "dirty" || !indexKeys(t)["proj:draft.md"] {
		t.Fatalf("dirty: %s %v", hubStateOf(t, "proj"), indexKeys(t))
	}
	if b, _ := os.ReadFile(filepath.Join(at, "draft.md")); !strings.Contains(string(b), "unsaved") {
		t.Fatal("a dirty hub was touched")
	}
	os.Remove(filepath.Join(at, "draft.md"))
	gitIn(t, at, "commit", "-q", "--allow-empty", "-m", "local")
	pushFile(t, work, "c.md", "# C\n")
	syncHubs(syncOpts{Fetch: true})
	if hubStateOf(t, "proj") != "diverged" {
		t.Fatalf("diverged: %s", hubStateOf(t, "proj"))
	}
}

func TestMissingRootKeepsCachedNotes(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "vault")
	writeFile(t, filepath.Join(dir, "a.md"), "# A\n")
	syncHome(t, &Hub{Name: "vault", Path: dir, Format: "plain"})
	syncHubs(syncOpts{})
	os.RemoveAll(dir)
	syncHubs(syncOpts{})
	if hubStateOf(t, "vault") != "missing" || !indexKeys(t)["vault:a.md"] {
		t.Fatalf("state %s keys %v", hubStateOf(t, "vault"), indexKeys(t))
	}
	syncHome(t, &Hub{Name: "mem", Path: filepath.Join(t.TempDir(), "*", "memory"), Format: "plain"})
	syncHubs(syncOpts{})
	if hubStateOf(t, "mem") != "ok" {
		t.Fatalf("a glob that matches nothing is empty, not missing: %s", hubStateOf(t, "mem"))
	}
}

func TestNestedHubIsNotIndexedTwice(t *testing.T) {
	vault := t.TempDir()
	writeFile(t, filepath.Join(vault, "home.md"), "# Home\n")
	writeFile(t, filepath.Join(vault, "Projects", "p", "kickoff.md"), "# Kickoff\n")
	syncHome(t, &Hub{Name: "vault", Path: vault, Format: "plain"}, &Hub{Name: "p", Path: filepath.Join(vault, "Projects", "p"), Format: "plain"})
	syncHubs(syncOpts{})
	k := indexKeys(t)
	if !k["p:kickoff.md"] || k["vault:Projects/p/kickoff.md"] || !k["vault:home.md"] {
		t.Fatalf("keys %v", k)
	}
}

func TestCheckIsFastOnLargeHub(t *testing.T) {
	dir := t.TempDir()
	for i := 0; i < 2000; i++ {
		writeFile(t, filepath.Join(dir, fmt.Sprintf("d%02d", i%40), fmt.Sprintf("n%04d.md", i)), fmt.Sprintf("# Note %d\nBody %d.\n", i, i))
	}
	syncHome(t, &Hub{Name: "big", Path: dir, Format: "plain"})
	if _, err := syncHubs(syncOpts{}); err != nil {
		t.Fatal(err)
	}
	start := time.Now()
	if _, err := syncHubs(syncOpts{}); err != nil {
		t.Fatal(err)
	}
	if d := time.Since(start); d > 1500*time.Millisecond {
		t.Fatalf("an unchanged 2,000-note hub took %v to check", d)
	}
}

func TestSyncIndexesVectorsForPersonalEntriesAndProjects(t *testing.T) {
	home := syncHome(t, &Hub{Name: "personal", Path: "~/.config/ctx/local", Mode: "editable", Format: "builtin:ctx-personal"})
	local := filepath.Join(home, ".config", "ctx", "local")
	writeFile(t, filepath.Join(local, "entries", "E.md"), "---\nid: E\ntitle: e\n---\n")
	argsLog := filepath.Join(home, "vexargs")
	bin := filepath.Join(t.TempDir(), "vex")
	os.WriteFile(bin, []byte("#!/bin/sh\necho \"$@\" >> "+argsLog+"\n"), 0o755)
	t.Setenv("CTX_VEX_BIN", bin)
	syncHubs(syncOpts{Fetch: true})
	b, _ := os.ReadFile(argsLog)
	if !strings.Contains(string(b), "--dir "+filepath.Join(local, "entries")) || !strings.Contains(string(b), "--dir "+filepath.Join(local, "projects")) {
		t.Fatalf("vex args:\n%s", b)
	}
	if strings.Contains(string(b), "--dir "+local+"\n") {
		t.Fatalf("the whole local/ folder was embedded:\n%s", b)
	}
	os.Remove(argsLog)
	syncHubs(syncOpts{Fetch: true})
	if _, err := os.Stat(argsLog); err == nil {
		t.Fatal("an unchanged hub is not embedded again")
	}
}

// ctx sync --check runs on every prompt: it must not walk the code roots for repos (hundreds of ms on a real
// machine). It reuses the repo-docs folders the last full sync found, and still sees edits inside them.
func TestCheckDoesNotRescanCodeRoots(t *testing.T) {
	home := syncHome(t, &Hub{Name: "repo-docs", Format: "builtin:repo-docs"})
	root := filepath.Join(home, "code")
	makeRepo(t, filepath.Join(root, "proj"), "", "# P\n")
	saveConfig(config{CodeRoots: []string{root}})
	writeFile(t, filepath.Join(root, "proj", "docs", "research", "2026-10-01-a.md"), "# A\n")
	if _, err := syncHubs(syncOpts{Fetch: true}); err != nil {
		t.Fatal(err)
	}
	scans := 0
	old := scanReposFn
	scanReposFn = func(roots []string) []repoInfo { scans++; return old(roots) }
	defer func() { scanReposFn = old }()
	writeFile(t, filepath.Join(root, "proj", "docs", "research", "2026-10-02-b.md"), "# B\n")
	if _, err := syncHubs(syncOpts{}); err != nil {
		t.Fatal(err)
	}
	if scans != 0 {
		t.Fatalf("a check walked the code roots %d times", scans)
	}
	if !indexKeys(t)["repo-docs:proj/docs/research/2026-10-02-b.md"] {
		t.Fatalf("an edit in a known docs folder is still picked up: %v", indexKeys(t))
	}
	if _, err := syncHubs(syncOpts{Fetch: true}); err != nil || scans == 0 {
		t.Fatalf("a full sync looks for new repos: %v %d", err, scans)
	}
}

// A git hub at the user's own path is their checkout: when it is on another branch, sync never moves that
// branch (no merge for the user), says so, and indexes the files as they are.
func TestSyncLeavesACheckoutOnAnotherBranchAlone(t *testing.T) {
	url, work := gitOrigin(t, map[string]string{"a.md": "# A\n"})
	at := filepath.Join(t.TempDir(), "proj")
	syncHome(t, &Hub{Name: "proj", Git: url, Path: at, Mode: "editable", Format: "plain"})
	syncHubs(syncOpts{Fetch: true})
	gitIn(t, at, "switch", "-q", "-c", "feature")
	before, _ := gitCmd(at, "rev-parse", "HEAD")
	pushFile(t, work, "c.md", "# C\n")
	syncHubs(syncOpts{Fetch: true})
	after, _ := gitCmd(at, "rev-parse", "HEAD")
	if before != after || fileExists(filepath.Join(at, "c.md")) {
		t.Fatal("sync moved the user's feature branch")
	}
	if hubStateOf(t, "proj") != "other-branch" || !indexKeys(t)["proj:a.md"] {
		t.Fatalf("state %s keys %v", hubStateOf(t, "proj"), indexKeys(t))
	}
}

// Vectors are built after the new index is installed (search works at once), and a vex run that fails or is
// killed leaves no fingerprint, so the next sync tries again.
func TestVectorsAfterInstallAndOnlyRecordedOnSuccess(t *testing.T) {
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, "a.md"), "# A\n")
	home := syncHome(t, &Hub{Name: "notes", Path: dir, Format: "plain"})
	log := filepath.Join(home, "vexlog")
	bin := filepath.Join(t.TempDir(), "vex")
	os.WriteFile(bin, []byte("#!/bin/sh\nif [ -f \""+filepath.Join(indexDir(), "index.db")+"\" ]; then echo installed >> "+log+"; else echo before >> "+log+"; fi\nexit 1\n"), 0o755)
	t.Setenv("CTX_VEX_BIN", bin)
	if _, err := syncHubs(syncOpts{Fetch: true}); err != nil {
		t.Fatal(err)
	}
	b, _ := os.ReadFile(log)
	if !strings.Contains(string(b), "installed") || strings.Contains(string(b), "before") {
		t.Fatalf("vex ran before the index was installed:\n%s", b)
	}
	if fileExists(vexFPPath("notes")) {
		t.Fatal("a failed vex run recorded its fingerprint")
	}
	os.WriteFile(bin, []byte("#!/bin/sh\nexit 0\n"), 0o755)
	syncHubs(syncOpts{Fetch: true})
	if !fileExists(vexFPPath("notes")) {
		t.Fatal("a successful run records its fingerprint")
	}
}

// An explicit sync (ctx sync, hub add/remove) waits for a running sync, then fails loudly instead of claiming
// work it did not do; the per-prompt check keeps returning the installed index.
func TestExplicitSyncWaitsThenFailsWhenLocked(t *testing.T) {
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, "a.md"), "# A\n")
	syncHome(t, &Hub{Name: "notes", Path: dir, Format: "plain"})
	if _, err := syncHubs(syncOpts{}); err != nil {
		t.Fatal(err)
	}
	os.WriteFile(filepath.Join(localCtxDir(), ".sync.lock"), []byte(fmt.Sprintf("%d\n", os.Getppid())), 0o644)
	old := lockWait
	lockWait = 300 * time.Millisecond
	defer func() { lockWait = old }()
	if _, err := syncHubs(syncOpts{Fetch: true, Wait: true}); err == nil || !strings.Contains(err.Error(), "another ctx sync") {
		t.Fatalf("explicit sync under a held lock: %v", err)
	}
	if _, err := syncHubs(syncOpts{}); err != nil {
		t.Fatalf("the check still answers: %v", err)
	}
	if err := hubCommand([]string{"add", t.TempDir(), "--name", "other"}); err == nil {
		t.Fatal("hub add must not claim success while another sync runs")
	}
}
