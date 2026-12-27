package main

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"

	"github.com/betterleaks/betterleaks/detect"
	"gopkg.in/yaml.v3"
)

// Hit is one finding that blocks a write or a push until it is cleared (hub routing spec §6.1).
type Hit struct {
	Check       string `json:"check"` // secret | hidden | path | block | origin
	Rule        string `json:"rule"`
	Where       string `json:"where"`
	Line        int    `json:"line,omitempty"`
	Excerpt     string `json:"excerpt"`
	Fingerprint string `json:"fingerprint"`
	Match       string `json:"-"` // the matched text: used for redaction, never printed
}

// hitFingerprint names one exact match: an allow clears that match only, not every hit of its rule.
func hitFingerprint(rule, match string) string {
	sum := sha256.Sum256([]byte(match))
	return rule + ":" + hex.EncodeToString(sum[:])[:12]
}

func maskMatch(m string) string {
	r := []rune(m)
	if len(r) <= 4 {
		return "****"
	}
	return string(r[:4]) + "…(" + strconv.Itoa(len(r)) + " chars)"
}

func newHit(check, rule, where, text, m string) Hit {
	line := 1
	if i := strings.Index(text, m); i >= 0 {
		line += strings.Count(text[:i], "\n")
	}
	return Hit{Check: check, Rule: rule, Where: where, Line: line, Excerpt: maskMatch(m), Fingerprint: hitFingerprint(rule, m), Match: m}
}

type secretFinding struct{ Rule, Match string }

// secretScanner finds secrets in text. The real one is Betterleaks; tests inject failures.
type secretScanner interface {
	Find(text string) ([]secretFinding, error)
}

// newSecretScanner builds Betterleaks' detector with its default rules. With no validation pool it makes no
// provider requests; IgnoreGitleaksAllow makes an allow marker inside the text unable to hide a secret.
var newSecretScanner = func() (secretScanner, error) {
	d, err := detect.NewDetectorDefaultConfig()
	if err != nil {
		return nil, err
	}
	d.IgnoreGitleaksAllow = true
	return betterleaksScanner{d}, nil
}

type betterleaksScanner struct{ d *detect.Detector }

func (b betterleaksScanner) Find(text string) (out []secretFinding, err error) {
	defer func() {
		if r := recover(); r != nil {
			err = fmt.Errorf("secret scanner: %v", r)
		}
	}()
	for _, f := range b.d.DetectString(text) {
		m := f.Secret
		if m == "" {
			m = f.Match
		}
		out = append(out, secretFinding{Rule: f.RuleID, Match: m})
	}
	return out, nil
}

var (
	scannerOnce sync.Once
	scannerMu   sync.Mutex
	scannerInst secretScanner
	scannerErr  error
)

// resetSecretScanner drops the built scanner (tests swap newSecretScanner).
func resetSecretScanner() { scannerOnce = sync.Once{}; scannerInst, scannerErr = nil, nil }

func secretsIn(text string) ([]secretFinding, error) {
	scannerOnce.Do(func() { scannerInst, scannerErr = newSecretScanner() })
	if scannerErr != nil {
		return nil, fmt.Errorf("secret scanner: %w", scannerErr)
	}
	scannerMu.Lock()
	defer scannerMu.Unlock()
	return scannerInst.Find(text)
}

// The team hub CI's PERSONAL_PATH and LOCAL_PATH (scripts/validate.py), ported. RE2 has no lookbehind, so
// LOCAL_PATH's "not after a word character or dot" is checked in code.
var (
	personalPathRe = regexp.MustCompile("\\.claude/projects/[^\\s`)<>]*/memory/[^\\s`)<>]+\\.md|\\.config/ctx/local/(entries|projects)/[^\\s`)<>]+\\.md")
	localPathRe    = regexp.MustCompile(`/Users/[^/\s]+/|/home/[^/\s]+/|[A-Z]:\\{1,2}Users\\{1,2}`)
)

func wordOrDot(b byte) bool {
	return b == '.' || b == '_' || b >= '0' && b <= '9' || b >= 'a' && b <= 'z' || b >= 'A' && b <= 'Z'
}

// blockList is one list of block patterns and where it came from (hub routing spec §4.3).
type blockList struct {
	Source   string
	Patterns []string
}

// scanTarget is what applies to writes into one hub: its visibility and the block lists that reach it.
type scanTarget struct {
	Hub    Hub
	Blocks []blockList
	Err    error // a block list that could not be read: every scan fails closed
}

// newScanTarget gathers the block lists for writes into target: the user's (hubs.yaml), every other hub's
// HUB.md "must not leave" list, and the team's block.yaml for the main team hub. Private targets get none.
func newScanTarget(target Hub, hubs []Hub, user []string) scanTarget {
	st := scanTarget{Hub: target}
	if target.Visibility != "team" {
		return st
	}
	if len(user) > 0 {
		st.Blocks = append(st.Blocks, blockList{"hubs-yaml", user})
	}
	for _, h := range hubs {
		if h.Name == target.Name {
			continue
		}
		if spec := hubSpecQuiet(h); spec != nil && len(spec.Block) > 0 {
			st.Blocks = append(st.Blocks, blockList{"hub", spec.Block}) // never the hub's name: it may be private
		}
	}
	if target.Name == mainTeamHub(hubs) || len(hubs) == 0 && target.Format == "builtin:ctx-agent" {
		l, err := teamBlockList(target.Root())
		if err != nil {
			st.Err = err
		}
		if len(l) > 0 {
			st.Blocks = append(st.Blocks, blockList{"team-block-yaml", l})
		}
	}
	return st
}

// hubSpecQuiet is a hub's parsed HUB.md, or nil for formats without one or a HUB.md that does not parse.
func hubSpecQuiet(h Hub) *HubSpec {
	if h.Format != "hub" && h.Format != "local" {
		return nil
	}
	b, err := os.ReadFile(hubSpecPath(h))
	if err != nil {
		return nil
	}
	s, err := parseHubSpec(string(b))
	if err != nil {
		return nil
	}
	return s
}

// teamBlockList reads block.yaml at the team hub's root: a YAML list of RE2 patterns.
func teamBlockList(root string) ([]string, error) {
	b, err := os.ReadFile(filepath.Join(root, "block.yaml"))
	if os.IsNotExist(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var l []string
	if err := yaml.Unmarshal(b, &l); err != nil {
		return nil, fmt.Errorf("block.yaml: %w", err)
	}
	return l, nil
}

// scan returns every deterministic hit in text bound for st.Hub: secrets and hidden characters in every hub; home paths and block
// lists in team-visibility hubs. An error means the text could not be checked: callers refuse writes to
// team-visibility hubs (fail closed).
func (st scanTarget) scan(where, text string) ([]Hit, error) {
	if st.Err != nil {
		return nil, st.Err
	}
	secrets, err := secretsIn(text)
	if err != nil {
		return nil, err
	}
	var hits []Hit
	for _, s := range secrets {
		hits = append(hits, newHit("secret", s.Rule, where, text, s.Match))
	}
	hits = append(hits, hiddenHits(where, text, frontmatterValues(text))...)
	if st.Hub.Visibility != "team" {
		return hits, nil
	}
	for _, m := range personalPathRe.FindAllString(text, -1) {
		hits = append(hits, newHit("path", "personal-path", where, text, m))
	}
	for _, loc := range localPathRe.FindAllStringIndex(text, -1) {
		if loc[0] > 0 && wordOrDot(text[loc[0]-1]) {
			continue
		}
		hits = append(hits, newHit("path", "local-path", where, text, text[loc[0]:loc[1]]))
	}
	for _, bl := range st.Blocks {
		for _, p := range bl.Patterns {
			re, err := regexp.Compile(p)
			if err != nil {
				return nil, fmt.Errorf("block pattern %q (%s) does not compile: %w", p, bl.Source, err)
			}
			for _, m := range re.FindAllString(text, -1) {
				hits = append(hits, newHit("block", "block-"+bl.Source, where, text, m))
			}
		}
	}
	return hits, nil
}
