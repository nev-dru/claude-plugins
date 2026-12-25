package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/oklog/ulid/v2"
)

// newEntry writes <dir>/entries/<ULID>.md from the hub entry template and returns its path. dir is the hub checkout (the promote flow passes --dir so it need not cd into the hub).
func newEntry(dir, kind, title string) (string, error) {
	if kind == "" || title == "" {
		return "", fmt.Errorf("usage: ctx new [--dir HUB] <kind> \"<title>\"")
	}
	if dir == "" {
		dir = "."
	}
	id := ulid.Make().String()
	q := strings.ReplaceAll(title, "'", "''")
	body := fmt.Sprintf(`---
schema: kb/v1
id: %s
kind: %s
title: '%s'
summary: 'CONFIRM: what it covers, when to use it, trigger terms (300 chars max)'
status: draft
owners: []
applies_to: []
labels: {}
sources: []
---
## Why

## Do
`, id, kind, q)
	entries := filepath.Join(dir, "entries")
	if err := os.MkdirAll(entries, 0o755); err != nil {
		return "", err
	}
	p := filepath.Join(entries, id+".md")
	return p, os.WriteFile(p, []byte(body), 0o644)
}
