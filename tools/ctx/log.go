package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"time"
)

func logDir() string {
	home, _ := os.UserHomeDir()
	d := filepath.Join(home, ".config", "ctx", "log")
	os.MkdirAll(d, 0o755)
	return d
}

// sessionID is the Claude Code session, when ctx runs inside one (spec §10 joins the log on it).
func sessionID() string {
	if s := os.Getenv("CLAUDE_CODE_SESSION_ID"); s != "" {
		return s
	}
	return os.Getenv("CLAUDE_SESSION_ID")
}

// logCall appends one JSON line; failures are ignored so logging never breaks a command.
func logCall(rec map[string]any) {
	rec["ts"] = time.Now().UTC().Format(time.RFC3339)
	rec["session"] = sessionID()
	b, _ := json.Marshal(rec)
	f, err := os.OpenFile(filepath.Join(logDir(), time.Now().UTC().Format("2006-01")+".jsonl"), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		return
	}
	defer f.Close()
	f.Write(append(b, '\n'))
}
