package main

import (
	"encoding/json"
	"os"
	"path/filepath"
)

// config is the user's local ctx settings (~/.config/ctx/config.json), a file the person edits by hand.
// hub_dir is a team hub's checkout: a first run registers its origin as the team hub.
type config struct {
	HubDir    string   `json:"hub_dir,omitempty"`
	CodeRoots []string `json:"code_roots,omitempty"` // where the personal layer looks for git repos
}

func configPath() string {
	home, _ := os.UserHomeDir()
	return filepath.Join(home, ".config", "ctx", "config.json")
}

func loadConfig() config {
	var c config
	if b, err := os.ReadFile(configPath()); err == nil {
		json.Unmarshal(b, &c)
	}
	if len(c.CodeRoots) == 0 {
		home, _ := os.UserHomeDir()
		for _, d := range []string{"dev", "Documents/code/src", "code", "src", "projects", "go/src"} {
			if st, err := os.Stat(filepath.Join(home, d)); err == nil && st.IsDir() {
				c.CodeRoots = append(c.CodeRoots, filepath.Join(home, d))
			}
		}
	}
	return c
}
