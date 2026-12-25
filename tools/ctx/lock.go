package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// hubLockWait is how long a write waits for another session's lock on the same hub.
var hubLockWait = 10 * time.Second

// hubLock takes ~/.config/ctx/locks/<hub>: a directory holding its owner's pid, shared with bin/ctx-promote
// (mkdir is atomic in Go and bash alike). A lock whose owner is gone is taken over.
func hubLock(name string) (func(), error) {
	dir := filepath.Join(localCtxDir(), "locks", name)
	if err := os.MkdirAll(filepath.Dir(dir), 0o755); err != nil {
		return nil, err
	}
	deadline := time.Now().Add(hubLockWait)
	for {
		if err := os.Mkdir(dir, 0o755); err == nil {
			os.WriteFile(filepath.Join(dir, "pid"), []byte(strconv.Itoa(os.Getpid())), 0o644)
			return func() { os.RemoveAll(dir) }, nil
		}
		b, _ := os.ReadFile(filepath.Join(dir, "pid"))
		if pid, _ := strconv.Atoi(strings.TrimSpace(string(b))); pid > 0 && syscall.Kill(pid, 0) != nil {
			os.RemoveAll(dir) // the owner is gone
			continue
		}
		if time.Now().After(deadline) {
			return nil, fmt.Errorf("%s is busy (another session)", name)
		}
		time.Sleep(100 * time.Millisecond)
	}
}
