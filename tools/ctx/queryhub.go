package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

var queryIDRe = regexp.MustCompile(`^[A-Za-z0-9._:/-]{1,200}$`)

const queryOutputCap = 1 << 20

// splitWords splits a command line into words: whitespace separates, single and double quotes group, and a
// backslash escapes the next character outside single quotes. No shell is involved.
func splitWords(s string) ([]string, error) {
	var out []string
	var cur strings.Builder
	in, esc := false, false
	var quote rune
	for _, r := range s {
		switch {
		case esc:
			cur.WriteRune(r)
			esc, in = false, true
		case quote != 0:
			if r == quote {
				quote = 0
			} else if r == '\\' && quote == '"' {
				esc = true
			} else {
				cur.WriteRune(r)
			}
		case r == '\\':
			esc, in = true, true
		case r == '\'' || r == '"':
			quote, in = r, true
		case r == ' ' || r == '\t' || r == '\n':
			if in {
				out = append(out, cur.String())
				cur.Reset()
				in = false
			}
		default:
			cur.WriteRune(r)
			in = true
		}
	}
	if quote != 0 || esc {
		return nil, fmt.Errorf("unbalanced quote or trailing backslash in %q", s)
	}
	if in {
		out = append(out, cur.String())
	}
	return out, nil
}

// queryArgs turns a query hub's command into arguments: the placeholder must be a whole word and becomes value
// as one argument (never re-split); ~ is expanded in every other word.
func queryArgs(command, placeholder, value string) ([]string, error) {
	words, err := splitWords(command)
	if err != nil {
		return nil, err
	}
	found := false
	for i, w := range words {
		switch {
		case w == placeholder:
			words[i], found = value, true
		case strings.Contains(w, placeholder):
			return nil, fmt.Errorf("%s must be a whole argument in %q", placeholder, command)
		default:
			words[i] = expandHome(w)
		}
	}
	if !found {
		return nil, fmt.Errorf("command %q has no %s argument", command, placeholder)
	}
	return words, nil
}

// cappedBuffer keeps at most n bytes and remembers whether more arrived.
type cappedBuffer struct {
	buf  bytes.Buffer
	n    int
	over bool
}

func (c *cappedBuffer) Write(p []byte) (int, error) {
	room := c.n - c.buf.Len()
	switch {
	case room <= 0:
		c.over = c.over || len(p) > 0
	case len(p) > room:
		c.buf.Write(p[:room])
		c.over = true
	default:
		c.buf.Write(p)
	}
	return len(p), nil
}

type queryHit struct {
	Card Card
	Text string // the full summary field, for ctx get
}

func jsonField(obj map[string]any, name string) string {
	if name == "" {
		return ""
	}
	switch v := obj[name].(type) {
	case string:
		return v
	case float64:
		return strconv.FormatFloat(v, 'f', -1, 64)
	case bool:
		return strconv.FormatBool(v)
	}
	return ""
}

// runQuery runs a query hub's search ({q}) or get ({id}) command and maps its JSON — an array, or an object with
// an array under "results" — to cards through the hub's map. Any failure returns an error; callers skip the hub.
func runQuery(h Hub, command, placeholder, value string) ([]queryHit, error) {
	if placeholder == "{id}" && !queryIDRe.MatchString(value) {
		return nil, fmt.Errorf("%q is not a result id", value)
	}
	args, err := queryArgs(command, placeholder, value)
	if err != nil {
		return nil, err
	}
	d, _ := time.ParseDuration(h.Timeout)
	if d <= 0 {
		d = 4 * time.Second
	}
	ctx, cancel := context.WithTimeout(context.Background(), d)
	defer cancel()
	cmd := exec.CommandContext(ctx, args[0], args[1:]...)
	cmd.WaitDelay = 200 * time.Millisecond
	out, errb := &cappedBuffer{n: queryOutputCap}, &cappedBuffer{n: 4096}
	cmd.Stdout, cmd.Stderr = out, errb
	err = cmd.Run()
	if ctx.Err() == context.DeadlineExceeded {
		return nil, fmt.Errorf("timed out after %s", d)
	}
	if err != nil {
		return nil, fmt.Errorf("%v: %s", err, firstLine(errb.buf.String()))
	}
	if out.over {
		return nil, fmt.Errorf("output over %d bytes", queryOutputCap)
	}
	var v any
	if err := json.Unmarshal(out.buf.Bytes(), &v); err != nil {
		return nil, fmt.Errorf("output is not JSON: %v", err)
	}
	list, _ := v.([]any)
	if m, ok := v.(map[string]any); ok {
		list, _ = m["results"].([]any)
	}
	var hits []queryHit
	for _, item := range list {
		obj, ok := item.(map[string]any)
		if !ok {
			continue
		}
		id, title := jsonField(obj, h.Map["id"]), jsonField(obj, h.Map["title"])
		if id == "" || title == "" {
			continue
		}
		text := jsonField(obj, h.Map["summary"])
		c := Card{Key: noteKey(h.Name, id, false), Hub: h.Name, ID: id, Kind: "result", Title: title,
			Summary: clip(strings.Join(strings.Fields(text), " "), 300), Scope: h.Name,
			Date: jsonField(obj, h.Map["date"]), Path: jsonField(obj, h.Map["path"]), Status: "active"}
		hits = append(hits, queryHit{Card: c, Text: text})
	}
	return hits, nil
}

func queryStatePath(name string) string { return filepath.Join(hubsDir(), name+".query-state") }

// recordQueryState keeps a query hub's last failure for ctx status and the pane; a success clears it.
func recordQueryState(name string, err error) {
	if err == nil {
		os.Remove(queryStatePath(name))
		return
	}
	os.MkdirAll(hubsDir(), 0o755)
	os.WriteFile(queryStatePath(name), []byte(time.Now().UTC().Format(time.RFC3339)+" "+err.Error()), 0o644)
}

// readQueryState returns "error" and the message when the hub's last query failed.
func readQueryState(name string) (string, string) {
	b, err := os.ReadFile(queryStatePath(name))
	if err != nil {
		return "", ""
	}
	return "error", strings.TrimSpace(string(b))
}

// getFromQueryHub answers `ctx get <hub>/<id>` for a query hub with its get command.
func getFromQueryHub(hubs []Hub, ref string, teamOnly bool) (string, error) {
	name, id, ok := strings.Cut(ref, "/")
	if !ok {
		return "", fmt.Errorf("no entry %s", ref)
	}
	for _, h := range hubs {
		if h.Name != name || h.Format != "query" {
			continue
		}
		if teamOnly && h.Visibility != "team" {
			return "", fmt.Errorf("%s is in a private hub, which this run cannot read", ref)
		}
		if h.Get == "" {
			return "", fmt.Errorf("hub %s has no get command", name)
		}
		hits, err := runQuery(h, h.Get, "{id}", id)
		recordQueryState(name, err)
		if err != nil {
			return "", fmt.Errorf("hub %s: %w", name, err)
		}
		if len(hits) == 0 {
			return "", fmt.Errorf("no result %s", ref)
		}
		return renderCard(hits[0].Card) + "\n\n" + hits[0].Text, nil
	}
	return "", fmt.Errorf("no entry %s", ref)
}
