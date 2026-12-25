package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// I4: a lock is stale only when its owner is gone; unlock never removes someone else's lock.
func TestLockFollowsItsOwner(t *testing.T) {
	personalHome(t)
	p := filepath.Join(localDir(), ".refresh.lock")
	os.MkdirAll(localDir(), 0o755)
	os.WriteFile(p, []byte(fmt.Sprintf("%d\n", os.Getppid())), 0o644) // a live process, old file
	old := time.Now().Add(-time.Hour)
	os.Chtimes(p, old, old)
	if _, ok := lockFile(p); ok {
		t.Fatal("a lock held by a live process must not be taken over, however old")
	}
	os.WriteFile(p, []byte("999999\n"), 0o644) // a dead process
	unlock, ok := lockFile(p)
	if !ok {
		t.Fatal("a dead owner's lock must be taken over")
	}
	os.WriteFile(p, []byte("1\n"), 0o644) // someone else's lock appears
	unlock()
	if _, err := os.Stat(p); err != nil {
		t.Fatal("unlock removed a lock it does not own")
	}
}

// I5: a sibling repo whose name extends this one's (app vs app-web) does not lend its memory.
func TestSiblingRepoMemoryIsNotClaimed(t *testing.T) {
	home, root := personalHome(t)
	repo := filepath.Join(root, "app")
	os.MkdirAll(filepath.Join(repo, "sub"), 0o755)
	mk := func(p string) string {
		d := filepath.Join(home, ".claude", "projects", slugRe.ReplaceAllString(p, "-"), "memory")
		os.MkdirAll(d, 0o755)
		os.WriteFile(filepath.Join(d, "MEMORY.md"), []byte("- x\n"), 0o644)
		return d
	}
	sibling := mk(filepath.Join(root, "app-web"))
	sub := mk(filepath.Join(repo, "sub"))
	got := strings.Join(claudeMemoryDirs(repo, []string{root}), "\n")
	if strings.Contains(got, sibling) || !strings.Contains(got, sub) {
		t.Fatalf("memory dirs:\n%s", got)
	}
}

// I6: different paths never share a project id.
func TestProjectIDsAreDistinct(t *testing.T) {
	home, _ := personalHome(t)
	a, b := projectID(filepath.Join(home, "dev", "foo", "bar")), projectID(filepath.Join(home, "dev", "foo-bar"))
	if a == b || !strings.HasPrefix(a, "P-dev-foo-bar-") {
		t.Fatalf("ids %q %q", a, b)
	}
}

// M4: odd repo names survive the project file's YAML.
func TestProjectFileQuotesValues(t *testing.T) {
	personalHome(t)
	r := repoInfo{Path: "/x/Project: Alpha #1", Remote: "git@github.com:me/a.git", Summary: "S."}
	fm, _ := frontmatterFromString(projectFile(r, nil))
	if fm["path"] != "/x/Project: Alpha #1" || fm["title"] != "Project: Alpha #1" {
		t.Fatalf("frontmatter %v", fm)
	}
}

// M7: a failed swap restores the previous index.
func TestSwapInRestoresOnFailure(t *testing.T) {
	src, _ := buildFixture(t)
	dir := filepath.Join(t.TempDir(), "hub")
	installFrom(filepath.Dir(src), dir)
	if err := swapIn(filepath.Join(t.TempDir(), "missing-stage"), dir); err == nil {
		t.Fatal("swapping in a missing stage must fail")
	}
	if _, err := verify(dir); err != nil {
		t.Fatalf("the previous index was lost: %v", err)
	}
}

// I9: `ctx sync --background` re-runs itself detached with the same flags, minus --background.
func TestBackgroundArgsDropTheFlag(t *testing.T) {
	got := strings.Join(withoutFlag([]string{"--if-newer", "--background", "--no-views"}, "--background"), " ")
	if got != "--if-newer --no-views" {
		t.Fatalf("args %q", got)
	}
}
