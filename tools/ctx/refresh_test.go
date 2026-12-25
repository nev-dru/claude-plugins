package main

import (
	"os"
	"path/filepath"
	"sync"
	"testing"
)

// Many sessions on one machine may sync at once while others search: every install must leave a
// complete, verifiable index in place, and readers must never be refused for long.
func TestConcurrentInstallsLeaveAValidIndex(t *testing.T) {
	home := t.TempDir()
	dir := filepath.Join(home, "hub")
	first, _ := buildFixture(t)
	if _, err := installFrom(filepath.Dir(first), dir); err != nil {
		t.Fatal(err)
	}
	var wg sync.WaitGroup
	errs := make(chan error, 16)
	for i := 0; i < 6; i++ {
		src, _ := buildFixture(t)
		wg.Add(2)
		go func(d string) { defer wg.Done(); _, err := installFrom(d, dir); errs <- err }(filepath.Dir(src))
		go func() {
			defer wg.Done()
			h, _, err := openFromFlagWithRetry(filepath.Join(dir, "index.db"))
			if err == nil {
				h.Close()
			}
			errs <- err
		}()
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		if err != nil {
			t.Fatalf("install or read failed during concurrent syncs: %v", err)
		}
	}
	if _, err := verify(dir); err != nil {
		t.Fatalf("final index invalid: %v", err)
	}
	if left, _ := filepath.Glob(filepath.Join(home, "hub.*")); len(left) != 0 {
		t.Fatalf("staging or old dirs left behind: %v", left)
	}
}

func TestInstallFromCopiesAndLeavesTheSourceIntact(t *testing.T) {
	src, _ := buildFixture(t)
	dir := filepath.Join(t.TempDir(), "hub")
	if _, err := installFrom(filepath.Dir(src), dir); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(src); err != nil {
		t.Fatal("a local build must stay where it was (ctx sync --from copies)")
	}
}
