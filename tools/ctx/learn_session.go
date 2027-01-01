package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

// sessionRepair is a repair found in a person's own session: a check they ran failed, files were edited, and
// the same check passed.
type sessionRepair struct {
	Check  string   `json:"check"`  // the command, as it was run
	Failed string   `json:"failed"` // the start of what the failing run printed
	Files  []string `json:"files"`  // edited between the failure and the pass
}

type sessionEvent struct {
	Command      string // a command that ended, or
	Failed       bool
	Output       string
	Dir          string    // where its last part ran
	Began, Ended time.Time // zero in a record that holds no times
	Edit         string    // a file an edit tool changed
}

// treeFile is a changed file of a working tree, with the time it was last written.
type treeFile struct {
	Path string
	At   time.Time
}

// checkCommandRe picks the commands that are checks: a build, a test run, a linter. A listing that fails until
// a file exists is no check.
var checkCommandRe = regexp.MustCompile(`(?i)(^|[^a-z0-9])(test|tests|check|lint|build|vet|verify|typecheck|compile|tsc|pytest|jest|vitest|rspec|mypy|ruff|eslint|clippy|golangci-lint|make)([^a-z0-9]|$)`)

// movesRe finds the folder that a part of a command moves to, quoted or not.
var movesRe = regexp.MustCompile(`(?:^|&&|;|\n)[ \t]*(?:cd|pushd)[ \t]+((?:"[^"]*"|'[^']*'|\\.|[^\s;&|<>()"'\\])+)`)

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
		Cwd       string `json:"cwd"`
		Timestamp string `json:"timestamp"`
		Message   struct {
			Content json.RawMessage `json:"content"`
		} `json:"message"`
	}
	type call struct {
		command, dir, edit string
		began              time.Time
	}
	pending := map[string]call{} // by tool use id
	var events []sessionEvent
	stood := ""
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 64<<20)
	for sc.Scan() {
		var l line
		if json.Unmarshal(sc.Bytes(), &l) != nil || l.Sidechain || (l.Type != "assistant" && l.Type != "user") {
			continue
		}
		// A call's own line can come late and name the folder that a call sent with it moved to, so a call starts
		// from where the last answer left the session.
		if l.Type == "user" || stood == "" {
			stood = l.Cwd
		}
		var blocks []block
		if json.Unmarshal(l.Message.Content, &blocks) != nil {
			continue
		}
		at, _ := time.Parse(time.RFC3339, l.Timestamp)
		for _, b := range blocks {
			switch b.Type {
			case "tool_use":
				if b.Name == "Bash" {
					command, _ := b.Input["command"].(string)
					pending[b.ID] = call{command: strings.TrimSpace(command), dir: ranIn(stood, command), began: at}
				} else if editTools[b.Name] {
					file, _ := b.Input["file_path"].(string)
					if file == "" {
						file, _ = b.Input["notebook_path"].(string)
					}
					pending[b.ID] = call{edit: file}
				}
			case "tool_result":
				what, ok := pending[b.UseID]
				if !ok {
					continue
				}
				delete(pending, b.UseID)
				text := resultText(b.Content)
				if what.edit != "" && !b.IsError {
					events = append(events, sessionEvent{Edit: what.edit})
				}
				if what.command != "" {
					events = append(events, sessionEvent{Command: what.command, Failed: b.IsError || failedRunRe.MatchString(text), Output: text,
						Dir: what.dir, Began: what.began, Ended: at})
				}
			}
		}
	}
	return events, sc.Err()
}

// ranIn is the folder that the last part of command ran in, for a session that stood in dir. The folder a record
// gives at the command's end is another one where the command failed, or moved out of the project: the session
// then stays where it stood. A folder named by a variable is kept as written, so that two runs of one command
// still agree and no other command is taken for it.
func ranIn(dir, command string) string {
	for _, m := range movesRe.FindAllStringSubmatch(command, -1) {
		to := strings.NewReplacer(`"`, "", "'", "", `\`, "").Replace(m[1])
		if !filepath.IsAbs(to) {
			to = filepath.Join(dir, to)
		}
		dir = to
	}
	return realPath(dir)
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

// changedSince lists the files of dir's repository that were written after since and that differ from the last
// commit or belong to a commit made since. A record names the files an edit tool changed and not those a shell
// command wrote, or an agent the session started, or the person in an editor: for these, the time on the file is
// the one trace, and only of its last write. A deleted file has none and is not listed.
func changedSince(dir string, since time.Time) []treeFile {
	if dir == "" || since.IsZero() {
		return nil
	}
	// A folder named by a variable, or removed since, is not there: the nearest one above it is asked.
	for !dirExists(dir) && dir != filepath.Dir(dir) {
		dir = filepath.Dir(dir)
	}
	root := git(dir, "rev-parse", "--show-toplevel")
	if root == "" {
		return nil
	}
	names := git(root, "diff", "--name-only", "-z", "HEAD") + "\x00" + git(root, "ls-files", "-z", "--others", "--exclude-standard") + "\x00" +
		git(root, "log", "--no-merges", "--since", since.Format(time.RFC3339), "--format=", "--name-only", "-z")
	own := realPath(localCtxDir()) + string(filepath.Separator)
	var out []treeFile
	for _, name := range dedupe(strings.FieldsFunc(names, func(r rune) bool { return r == 0 || r == '\n' })) {
		file := filepath.Join(root, filepath.FromSlash(name))
		if info, err := os.Lstat(file); err == nil && !info.IsDir() && info.ModTime().After(since) && !strings.HasPrefix(file, own) {
			out = append(out, treeFile{Path: file, At: info.ModTime()})
		}
	}
	return out
}

// endsWith reports whether command ran check as its last part, as in `sed -i … && make check`. A command's exit
// status is that of its last part, so a command that goes on after the check says nothing of it.
func endsWith(command, check string) bool {
	before, ok := strings.CutSuffix(command, check)
	before = strings.TrimRight(before, " \t")
	return ok && (before == "" || strings.HasSuffix(before, "&&") || strings.HasSuffix(before, ";") || strings.HasSuffix(before, "\n"))
}

// realPath is a path with its links resolved, so that one file named two ways is listed once.
func realPath(file string) string {
	if real, err := filepath.EvalSymlinks(file); err == nil {
		return real
	}
	return file
}

// findSessionRepair applies the merged-request rule to a session: a check command failed, files were changed, the
// same command passed in the same folder, and nothing was changed after. A pass with no change since the failure
// is a flaky check and never counts, and neither does a pass after the check's own definition or tests were
// changed. Where several checks qualify, the one that passed last is taken. Files under ctx's own folder are
// ctx's bookkeeping.
func findSessionRepair(events []sessionEvent, extra []string) *sessionRepair {
	own := localCtxDir() + string(filepath.Separator)
	type state struct {
		failedAt, passedAt int
		output             string
		flaky              bool
		files              []string
		ok                 bool
		passed             time.Time
		tree               []treeFile
	}
	type check struct{ dir, command string }
	checks := map[check]*state{}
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
		if e.Failed {
			name := check{e.Dir, e.Command}
			s := checks[name]
			if s == nil {
				s = &state{passedAt: -1}
				checks[name] = s
			}
			s.failedAt, s.output, s.ok = i, e.Output, false
			continue
		}
		for name, s := range checks {
			if e.Dir != name.dir || !endsWith(e.Command, name.command) {
				continue
			}
			s.passedAt, s.passed = i, e.Ended
			if s.failedAt < 0 {
				continue
			}
			s.files = nil
			for _, ed := range edits {
				if ed.at > s.failedAt {
					s.files = append(s.files, realPath(ed.file))
				}
			}
			// What the check itself writes while it runs is no change to the code. Where the command did more
			// than run the check, the time on a file cannot tell the two apart, and its change counts.
			until, later := e.Ended, false
			if name.command == e.Command {
				until = e.Began
			}
			s.tree = changedSince(e.Dir, events[s.failedAt].Ended)
			for _, f := range s.tree {
				if f.At.After(e.Ended) {
					later = later || !slices.ContainsFunc(events[i+1:], func(next sessionEvent) bool {
						return next.Edit != "" && realPath(next.Edit) == f.Path
					})
				} else if !f.At.After(until) {
					s.files = append(s.files, f.Path)
				}
			}
			// A file written after the pass may have been written before it as well, so its check is not called flaky,
			// unless an edit the record holds is what wrote it later.
			s.ok, s.flaky = len(s.files) > 0, s.flaky || len(s.files) == 0 && !later
			s.failedAt = -1
		}
	}
	var best *state
	var command string
	for name, s := range checks {
		if !s.ok || s.flaky || s.passedAt < lastEdit {
			continue
		}
		edited := false
		for _, f := range s.tree {
			edited = edited || f.At.After(s.passed)
		}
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
			best, command = s, name.command
		}
	}
	if best == nil {
		return nil
	}
	out, _ := cutRunes(strings.TrimSpace(best.output), 400)
	return &sessionRepair{Check: command, Failed: out, Files: dedupe(best.files)}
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
