package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// placeOut is where ctx place prints; tests capture it.
var placeOut io.Writer = os.Stdout

// placeCommand: ctx place signals [items.json] | apply [plan.json] [--dir hub=dir]... | session | cleanup.
func placeCommand(args []string, indexFlag string) error {
	if len(args) == 0 {
		return fmt.Errorf("usage: ctx place signals [items.json] | apply [plan.json] [--dir HUB=DIR]... | session | cleanup")
	}
	session := placeSession()
	dir, err := pendingDir(session)
	if err != nil {
		return err
	}
	switch args[0] {
	case "session":
		fmt.Fprintln(placeOut, dir)
		return nil
	case "cleanup":
		return os.RemoveAll(dir)
	case "signals":
		file := filepath.Join(dir, "items.json")
		if len(args) > 1 {
			file = args[1]
		}
		var items []PlaceItem
		if err := readJSONFile(file, &items); err != nil {
			return err
		}
		h, _, err := openFromFlag(indexFlag)
		if err != nil {
			return err
		}
		defer h.Close()
		cwd, _ := os.Getwd()
		out, err := placeSignals(h.DB, resolvedHubs(), loadRegistryExtras(), items, placeEnv{Cwd: cwd, Repo: repoName(), Session: session, TeamOnly: teamOnly()})
		if err != nil {
			return err
		}
		b, _ := json.MarshalIndent(out, "", "  ")
		fmt.Fprintln(placeOut, string(b))
		return nil
	case "apply":
		return placeApplyCommand(args[1:], indexFlag, session, dir)
	}
	return fmt.Errorf("unknown place command %q (signals, apply, session, cleanup)", args[0])
}

func readJSONFile(file string, v any) error {
	b, err := os.ReadFile(file)
	if err != nil {
		return err
	}
	if err := json.Unmarshal(b, v); err != nil {
		return fmt.Errorf("%s: %w", file, err)
	}
	return nil
}

// dirFlags collects --dir hub=dir.
type dirFlags map[string]string

func (d dirFlags) String() string { return fmt.Sprint(map[string]string(d)) }
func (d dirFlags) Set(s string) error {
	k, v, ok := strings.Cut(s, "=")
	if !ok || k == "" || v == "" {
		return fmt.Errorf("--dir wants hub=dir, got %q", s)
	}
	d[k] = v
	return nil
}

// placeApplyCommand: ctx place apply [plan.json] [--dir hub=dir]… (hub routing spec §5.2). The plan is kept in
// the session folder, where ctx-promote reads its allows. Exit 1 when any row was refused.
func placeApplyCommand(args []string, indexFlag, session, dir string) error {
	fs := flag.NewFlagSet("place apply", flag.ContinueOnError)
	dirs := dirFlags{}
	fs.Var(dirs, "dir", "")
	flagArgs, pos := splitArgs(fs, args)
	if err := fs.Parse(flagArgs); err != nil {
		return err
	}
	file := filepath.Join(dir, "plan.json")
	if len(pos) > 0 {
		file = pos[0]
	}
	var rows []PlanRow
	if err := readJSONFile(file, &rows); err != nil {
		return err
	}
	if abs, _ := filepath.Abs(file); abs != filepath.Join(dir, "plan.json") {
		b, _ := os.ReadFile(file)
		if err := os.WriteFile(filepath.Join(dir, "plan.json"), b, 0o600); err != nil {
			return err
		}
	}
	h, _, err := openFromFlag(indexFlag)
	if err != nil {
		return err
	}
	defer h.Close()
	res, err := placeApply(h.DB, resolvedHubs(), loadRegistryExtras(), rows, applyEnv{PendingDir: dir, Dirs: dirs,
		Review: os.Getenv("CTX_REVIEW") != "", Now: time.Now()})
	if err != nil {
		return err
	}
	b, _ := json.MarshalIndent(res, "", "  ")
	fmt.Fprintln(placeOut, string(b))
	if len(res.Refused) > 0 {
		return fmt.Errorf("%d row(s) refused; nothing was written for them (see refused above)", len(res.Refused))
	}
	return nil
}
