package main

import (
	"fmt"
	"os"
	"path/filepath"
)

// indexDir holds the combined index this machine builds from its hubs (ctx sync).
func indexDir() string { return filepath.Join(localCtxDir(), "index") }

// locateIndex: --index flag → ./.ctx/index.db → ~/.config/ctx/index/index.db; the manifest sits beside the index.
func locateIndex(flagValue string) (string, string, error) {
	for _, c := range []string{flagValue, filepath.Join(".ctx", "index.db"), filepath.Join(indexDir(), "index.db")} {
		if c == "" {
			continue
		}
		if _, err := os.Stat(c); err == nil {
			return c, filepath.Join(filepath.Dir(c), "manifest.json"), nil
		}
	}
	return "", "", fmt.Errorf("no index found (looked for --index, ./.ctx/index.db, %s); run `ctx sync`", filepath.Join(indexDir(), "index.db"))
}
