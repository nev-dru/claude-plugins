package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

func vexDBPath(name string) string { return filepath.Join(hubsDir(), name+".vex.db") }
func vexFPPath(name string) string { return filepath.Join(hubsDir(), name+".vex.fp") }

// indexVectors (re)builds a vector hub's vex database over its read roots, unless it was already built from
// this fingerprint. Each root is bounded by vexIndexTimeout, so a hung Ollama never blocks a sync for long. The
// fingerprint is recorded only when every root indexed completely, so a failed or killed run is retried.
func indexVectors(h Hub, roots []string, fp string) bool {
	if !vexAvailable() || len(roots) == 0 {
		return false
	}
	if b, err := os.ReadFile(vexFPPath(h.Name)); err == nil && string(b) == fp {
		return true
	}
	os.MkdirAll(hubsDir(), 0o755)
	ok := true
	for _, d := range roots {
		ctx, cancel := context.WithTimeout(context.Background(), vexIndexTimeout)
		cmd := exec.CommandContext(ctx, vexBin(), "--db", vexDBPath(h.Name), "--model", personalModel, "index", "--dir", d)
		cmd.WaitDelay = time.Second
		if err := cmd.Run(); err != nil || ctx.Err() != nil {
			ok = false
		}
		cancel()
	}
	if ok {
		os.WriteFile(vexFPPath(h.Name), []byte(fp), 0o644)
	}
	return ok
}

// vectorSearch returns file paths ranked by embedding similarity (keyword ranking comes from the index), or
// nil when vex is missing, slow or fails.
func vectorSearch(h Hub, query string, limit int) []string {
	if !vexAvailable() || !fileExists(vexDBPath(h.Name)) || strings.TrimSpace(query) == "" {
		return nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), vexSearchTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, vexBin(), "--db", vexDBPath(h.Name), "--model", personalModel, "search", "--json",
		"--vector-only", "--limit", fmt.Sprint(limit*3), "--", query)
	cmd.WaitDelay = 200 * time.Millisecond // a killed vex's children must not hold the pipe open
	out, err := cmd.Output()
	if err != nil {
		return nil
	}
	var hits []struct {
		Path string `json:"path"`
	}
	if json.Unmarshal(out, &hits) != nil {
		return nil
	}
	seen := map[string]bool{}
	var paths []string
	for _, x := range hits {
		if x.Path == "" || seen[x.Path] {
			continue
		}
		seen[x.Path] = true
		if paths = append(paths, x.Path); len(paths) == limit {
			break
		}
	}
	return paths
}
