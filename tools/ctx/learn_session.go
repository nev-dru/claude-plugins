package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

// sessionRepair is a repair found in a person's own session: a check they ran failed, files were edited, and
// the same check passed.
type sessionRepair struct {
	Check  string   `json:"check"`  // the command, as it was run
	Failed string   `json:"failed"` // the start of what the failing run printed
	Files  []string `json:"files"`  // edited between the failure and the pass
}

type sessionEvent struct {
	Command string // a command that ended, or
	Failed  bool
	Output  string
	Edit    string // a file an edit tool changed
}

// checkCommandRe picks the commands that are checks: a build, a test run, a linter. A listing that fails until
// a file exists is no check.
var checkCommandRe = regexp.MustCompile(`(?i)(^|[^a-z0-9])(test|tests|check|lint|build|vet|verify|typecheck|compile|tsc|pytest|jest|vitest|rspec|mypy|ruff|eslint|clippy|golangci-lint|make)([^a-z0-9]|$)`)

// failedRunRe is how a session's record opens the result of a command that ended with a failure.
var failedRunRe = regexp.MustCompile(`^(Error: )?Exit code [1-9]\d*\b`)

var editTools = map[string]bool{"Edit": true, "Write": true, "MultiEdit": true, "NotebookEdit": true}

// transcriptPath finds this session's record among Claude Code's own files.
func transcriptPath() (string, error) {
	id := sessionID()
	if id == "" || !sessionNameRe.MatchString(id) {
		return "", fmt.Errorf("not inside a Claude Code session: name its record with --transcript")
	}
	root := os.Getenv("CLAUDE_CONFIG_DIR")
	if root == "" {
		home, _ := os.UserHomeDir()
		root = filepath.Join(home, ".claude")
	}
	found, _ := filepath.Glob(filepath.Join(root, "projects", "*", id+".jsonl"))
	if len(found) == 0 {
		return "", fmt.Errorf("this session's record was not found under %s", filepath.Join(root, "projects"))
	}
	return found[0], nil
}

// readSessionEvents reads the commands and edits of the session's own thread, in order. Work a subagent did is
// left out: its record carries no outcome the person saw.
func readSessionEvents(file string) ([]sessionEvent, error) {
	f, err := os.Open(file)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	type block struct {
		Type    string          `json:"type"`
		ID      string          `json:"id"`
		Name    string          `json:"name"`
		Input   map[string]any  `json:"input"`
		UseID   string          `json:"tool_use_id"`
		IsError bool            `json:"is_error"`
		Content json.RawMessage `json:"content"`
	}
	type line struct {
		Type      string `json:"type"`
		Sidechain bool   `json:"isSidechain"`
		Message   struct {
			Content json.RawMessage `json:"content"`
		} `json:"message"`
	}
	pending := map[string]string{} // tool use id → the command, or "\x00"+file for an edit
	var events []sessionEvent
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 64<<20)
	for sc.Scan() {
		var l line
		if json.Unmarshal(sc.Bytes(), &l) != nil || l.Sidechain || (l.Type != "assistant" && l.Type != "user") {
			continue
		}
		var blocks []block
		if json.Unmarshal(l.Message.Content, &blocks) != nil {
			continue
		}
		for _, b := range blocks {
			switch b.Type {
			case "tool_use":
				if b.Name == "Bash" {
					pending[b.ID], _ = b.Input["command"].(string)
				} else if editTools[b.Name] {
					file, _ := b.Input["file_path"].(string)
					if file == "" {
						file, _ = b.Input["notebook_path"].(string)
					}
					pending[b.ID] = "\x00" + file
				}
			case "tool_result":
				what, ok := pending[b.UseID]
				if !ok {
					continue
				}
				delete(pending, b.UseID)
				text := resultText(b.Content)
				if file, isEdit := strings.CutPrefix(what, "\x00"); isEdit {
					if !b.IsError && file != "" {
						events = append(events, sessionEvent{Edit: file})
					}
					continue
				}
				if strings.TrimSpace(what) != "" {
					events = append(events, sessionEvent{Command: strings.TrimSpace(what), Failed: b.IsError || failedRunRe.MatchString(text), Output: text})
				}
			}
		}
	}
	return events, sc.Err()
}

// resultText is a tool result's text, whether the record holds it as one string or as parts.
func resultText(raw json.RawMessage) string {
	var s string
	if json.Unmarshal(raw, &s) == nil {
		return s
	}
	var parts []struct {
		Text string `json:"text"`
	}
	json.Unmarshal(raw, &parts)
	var out []string
	for _, p := range parts {
		out = append(out, p.Text)
	}
	return strings.Join(out, "\n")
}

// findSessionRepair applies the merged-request rule to a session: the same check command failed, files were
// edited, it passed, and nothing was edited after. A pass with no edit since the failure is a flaky check and
// never counts, and neither does a pass after the check's own definition or tests were edited. Where several
// checks qualify, the one that passed last is taken. Edits under ctx's own folder are ctx's bookkeeping.
func findSessionRepair(events []sessionEvent, extra []string) *sessionRepair {
	own := localCtxDir() + string(filepath.Separator)
	type state struct {
		failedAt, passedAt int
		output             string
		flaky              bool
		files              []string
		ok                 bool
	}
	checks := map[string]*state{}
	lastEdit := -1
	var edits []struct {
		at   int
		file string
	}
	for i, e := range events {
		if e.Edit != "" {
			if !strings.HasPrefix(e.Edit, own) {
				lastEdit = i
				edits = append(edits, struct {
					at   int
					file string
				}{i, e.Edit})
			}
			continue
		}
		if !checkCommandRe.MatchString(e.Command) {
			continue
		}
		s := checks[e.Command]
		if s == nil {
			s = &state{failedAt: -1, passedAt: -1}
			checks[e.Command] = s
		}
		if e.Failed {
			s.failedAt, s.output, s.ok = i, e.Output, false
			continue
		}
		s.passedAt = i
		if s.failedAt < 0 {
			continue
		}
		s.files, s.ok = nil, true
		for _, ed := range edits {
			if ed.at > s.failedAt {
				s.files = append(s.files, ed.file)
			}
		}
		if len(s.files) == 0 {
			s.flaky = true
		}
		s.failedAt = -1
	}
	var best *state
	var name string
	for cmd, s := range checks {
		if !s.ok || s.flaky || s.passedAt < lastEdit {
			continue
		}
		edited := false
		for _, f := range s.files {
			// An edit's state is not recorded, so any test or check file among them rules the repair out.
			if editsCheck(learnFile{Path: f, Status: "modified"}, extra) {
				edited = true
			}
		}
		if edited {
			continue
		}
		if best == nil || s.passedAt > best.passedAt {
			best, name = s, cmd
		}
	}
	if best == nil {
		return nil
	}
	out, _ := cutRunes(strings.TrimSpace(best.output), 400)
	return &sessionRepair{Check: name, Failed: out, Files: dedupe(best.files)}
}

// learnSession prints the repair this session holds, for /ctx:promote to offer as a note.
func learnSession(transcript string, extra []string) error {
	if transcript == "" {
		var err error
		if transcript, err = transcriptPath(); err != nil {
			return err
		}
	}
	events, err := readSessionEvents(transcript)
	if err != nil {
		return err
	}
	out := struct {
		Repairs []sessionRepair `json:"repairs"`
	}{Repairs: []sessionRepair{}}
	if r := findSessionRepair(events, extra); r != nil {
		out.Repairs = append(out.Repairs, *r)
	}
	b, _ := json.MarshalIndent(out, "", "  ")
	fmt.Fprintln(learnOut, string(b))
	return nil
}
