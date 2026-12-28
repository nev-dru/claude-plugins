package main

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"

	leakrules "github.com/betterleaks/betterleaks/config"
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

// proseEnds lets a key end where a sentence or Markdown goes on right after it. Most Betterleaks rules end a key at
// white space, a quote or a semicolon only, as code does, and miss the one in "use <key>, never the old one". A full
// stop ends a key unless a name goes on after it, as in a host name or logo-<checksum>.png.
//
// Each pair is an ending of Betterleaks' rules and the same ending with the marks added. An ending that a new version
// spells another way is left as it is, and TestKeyBeforePunctuation then fails.
var proseEnds = strings.NewReplacer(
	`)(?:\\?['"\x60]|[\s;]|\\[nr]|$)`, `)(?:\\?['"\x60]|[\s;]|\\[nr]|$|`+proseMark+`)`, // the one most rules share
	`(?:\s|\z)'''`, `(?:\s|\z|`+proseMark+`)'''`, // curl -u; the quotes close the rule in Betterleaks' TOML
	`(?:$|[\\'"\x60\s<),])`, `(?:$|[\\'"\x60\s<),]|`+proseMark+`)`, // an Azure client secret
)

const proseMark = `[,:!?)\]}>*|…—”’]|\.(?:[^\w-]|$)`

// newSecretScanner builds Betterleaks' detector with its default rules, and one with proseEnds. With no validation pool
// it makes no provider requests; IgnoreGitleaksAllow makes an allow marker inside the text unable to hide a secret.
var newSecretScanner = func() (secretScanner, error) {
	var s betterleaksScanner
	for _, rules := range []string{leakrules.DefaultConfig, proseEnds.Replace(leakrules.DefaultConfig)} {
		cfg, err := leakrules.ParseTOMLString(rules, "")
		if err != nil {
			return nil, err
		}
		d := detect.NewDetector(cfg)
		d.IgnoreGitleaksAllow = true
		s = append(s, d)
	}
	return s, nil
}

// betterleaksScanner is the detectors that read each text. The default rules read it on their own first, because a
// rule with more endings can also lose a key: in setenv(api_token, client_secret, "<key>") it takes client_secret for
// the value of api_token, drops that as no key, and reads on behind it.
type betterleaksScanner []*detect.Detector

func (b betterleaksScanner) Find(text string) (out []secretFinding, err error) {
	defer func() {
		if r := recover(); r != nil {
			err = fmt.Errorf("secret scanner: %v", r)
		}
	}()
	for _, d := range b {
		before := out
		for _, f := range d.DetectString(text) {
			m := f.Secret
			if m == "" {
				m = f.Match
			}
			if !slices.ContainsFunc(before, func(s secretFinding) bool { return s.Match == m }) {
				out = append(out, secretFinding{Rule: f.RuleID, Match: m})
			}
		}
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
		l, err := hubBlockList(h)
		st.fail(err)
		if len(l) > 0 {
			st.Blocks = append(st.Blocks, blockList{"hub", l}) // never the hub's name: it may be private
		}
	}
	if target.Name == mainTeamHub(hubs) || len(hubs) == 0 && target.Format == "builtin:ctx-agent" {
		l, err := teamBlockList(target)
		st.fail(err)
		if len(l) > 0 {
			st.Blocks = append(st.Blocks, blockList{"team-block-yaml", l})
		}
	}
	return st
}

// fail records a block list that could not be read, beside the ones before it: the person corrects every file at once.
func (st *scanTarget) fail(err error) {
	switch {
	case err == nil:
	case st.Err == nil:
		st.Err = err
	default:
		st.Err = fmt.Errorf("%w; %w", st.Err, err)
	}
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

// hubBlockList is the terms that must not leave a hub: those its own HUB.md lists (hub routing spec §4.3) and those
// only the person's accepted draft does. Its error names the file to correct and never a term, because the terms are
// private.
func hubBlockList(h Hub) ([]string, error) {
	own, err := ownBlockList(h)
	if err != nil {
		return nil, err
	}
	kept, err := draftOnlyTerms(h, own)
	return append(own, kept...), err
}

func unreadableList(h Hub, format string, args ...any) error {
	return fmt.Errorf("the terms that must not leave hub %s cannot be read: "+format, append([]any{h.Name}, args...)...)
}

// draftOnlyTerms is the block terms of the person's accepted draft that own, the list of the hub's own HUB.md, does not
// hold. They count in every format: the person took none of them back when the hub got its own file.
func draftOnlyTerms(h Hub, own []string) ([]string, error) {
	p := acceptedSpecPath(h.Name)
	b, err := os.ReadFile(p)
	if os.IsNotExist(err) {
		return nil, nil
	}
	if err != nil {
		return nil, unreadableList(h, "%w", err)
	}
	l, err := blockListOf(string(b))
	if err != nil {
		return nil, unreadableList(h, "correct %s: %w", p, err)
	}
	return slices.DeleteFunc(l, func(term string) bool { return slices.Contains(own, term) }), nil
}

// ownBlockList is the terms a hub's own HUB.md says must not leave it, also when another line of the file is wrong. The
// format does not matter: a hub that ctx does not read by its HUB.md can hold one. The file in the hub's folder and the
// one its branch held at the last fetch both count, because either can hold a term the other does not: the branch one a
// teammate pushed since, the folder one that is not pushed yet.
func ownBlockList(h Hub) ([]string, error) {
	l, err := folderBlockList(h)
	if err != nil {
		return nil, err
	}
	b, err := os.ReadFile(fetchedPath(h.Name, "HUB.md"))
	if os.IsNotExist(err) { // no git hub, or not fetched since ctx keeps this copy
		return l, nil
	}
	if err != nil {
		return nil, unreadableList(h, "%w", err)
	}
	branch, err := blockListOf(string(b))
	if err != nil {
		return nil, unreadableList(h, "correct HUB.md on %s in %s: %w", h.Branch, shownAddress(h.Git), err)
	}
	for _, term := range branch {
		l = appendUnique(l, term)
	}
	return l, nil
}

// folderBlockList is the block list of the HUB.md in the hub's folder or, while the folder is away, of the last one ctx
// read there.
func folderBlockList(h Hub) ([]string, error) {
	fail := func(format string, args ...any) ([]string, error) { return nil, unreadableList(h, format, args...) }
	root := h.Root()
	if root == "" { // a search tool or the code roots: no folder of its own
		return nil, nil
	}
	p, managed := filepath.Join(root, "HUB.md"), h.Git != "" && h.Path == ""
	b, err := os.ReadFile(p)
	if err == nil {
		l, err := blockListOf(string(b))
		if err != nil {
			if managed { // an edit in ctx's own clone reaches nobody and stops the clone's updates
				p = "HUB.md in " + shownAddress(h.Git) + " (ctx reads its copy, " + p + ")"
			}
			return fail("correct %s: %w", p, err)
		}
		return l, nil
	}
	if !os.IsNotExist(err) {
		return fail("%w", err)
	}
	back := "bring the folder back and run ctx sync"
	if managed {
		back = "run ctx sync to clone it again"
	}
	gone := "if the hub is gone for good, run ctx hub remove " + h.Name
	b, err = os.ReadFile(syncedSpecPath(h.Name))
	switch {
	case err == nil:
		l, err := blockListOf(string(b))
		if err != nil {
			return fail("HUB.md is not in %s, and the last one ctx read there is wrong (%w); %s, then correct it; %s", root, err, back, gone)
		}
		return l, nil
	case !os.IsNotExist(err):
		return fail("%w", err)
	case dirExists(root) || previousStates()[h.Name].Notes == 0:
		return nil, nil
	}
	return fail("its folder %s is not there, and ctx has not kept the list; %s; %s", root, back, gone)
}

// blockListOf is the block list of a HUB.md's text; text that is empty or holds no list blocks nothing.
func blockListOf(text string) ([]string, error) {
	if spec, err := parseHubSpec(text); err == nil {
		return spec.Block, nil
	}
	return blockTerms(text)
}

var (
	blockLineRe  = regexp.MustCompile(`^["']?block["']?[ \t]*:(\s|$)`)
	blockKeyRe   = regexp.MustCompile(`block["']?\s*:`)         // also after a letter: a lost line break joins the key to the line above
	blockStartRe = regexp.MustCompile(`^[^\w#]*block["']?\s*:`) // outside the frontmatter, where a sentence may say block:
	topKeyRe     = regexp.MustCompile(`^["']?\w[\w-]*["']?[ \t]*:(\s|$)`)
	listItemRe   = regexp.MustCompile(`^\s*-(\s|$)`)
)

// blockTerms reads the block list of a HUB.md that does not parse, from its own lines: one top-level block key, up to
// the next top-level key. Where the mistake may have cut the list short it returns an error that names the line:
// a list that lost a term would let that term leave the hub, and nothing would say so.
func blockTerms(text string) ([]string, error) {
	if strings.Contains(text, "\x00") { // UTF-16, as some Windows editors save it: no line would match below
		return nil, errors.New("it is not UTF-8 text")
	}
	text = strings.NewReplacer("\r\n", "\n", "\r", "\n").Replace(strings.TrimPrefix(text, "\ufeff"))
	lines := strings.Split(text, "\n")
	end := 0 // the line that closes the frontmatter; 0 when there is none
	if lines[0] == "---" {
		end = 1 + slices.IndexFunc(lines[1:], func(l string) bool { return strings.HasPrefix(l, "---") })
	}
	key, inBlock, listMayFollow := 0, false, false
	var own []string
	for i, l := range lines {
		if i == 0 && end > 0 {
			continue
		}
		if i >= end {
			if blockStartRe.MatchString(l) {
				return nil, fmt.Errorf("line %d starts a block list outside the frontmatter, the lines from the first --- to the next", i+1)
			}
			continue
		}
		t := strings.TrimSpace(l)
		note, item := t == "" || t[0] == '#', listItemRe.MatchString(l)
		switch {
		case note:
		case blockKeyRe.MatchString(l):
			if !blockLineRe.MatchString(l) {
				return nil, fmt.Errorf("line %d names block where no top-level key stands", i+1)
			}
			if key > 0 {
				return nil, fmt.Errorf("lines %d and %d both start a block list", key, i+1)
			}
			key, inBlock = i+1, true
		case topKeyRe.MatchString(l):
			inBlock = false
		case item && !listMayFollow: // its key is gone, or another key was put into the middle of its list
			return nil, fmt.Errorf("line %d is a list item that belongs to no list", i+1)
		}
		if inBlock {
			own = append(own, l)
		}
		if !note {
			listMayFollow = inBlock || item || strings.HasSuffix(t, ":")
		}
	}
	var s struct {
		Block []string `yaml:"block"`
	}
	if yaml.Unmarshal([]byte(strings.Join(own, "\n")), &s) != nil {
		return nil, fmt.Errorf("the block list at line %d is not a list of terms", key) // the parser's own words can quote one
	}
	return s.Block, nil
}

// teamBlockList is the terms that must not enter a team hub in the older layout: a YAML list of RE2 patterns in the
// block.yaml at its root. As with a HUB.md, the file on the hub's branch and the one in its folder both count.
func teamBlockList(h Hub) ([]string, error) {
	var l []string
	if h.Git != "" {
		// Not the kept copy first: bin/ctx-promote fetches the branch just before it writes and pushes a note, so the
		// repository can hold a newer file than the last sync kept.
		b, err := branchFile(h, "block.yaml")
		if err != nil {
			b, err = os.ReadFile(fetchedPath(h.Name, "block.yaml"))
		}
		if err != nil && !os.IsNotExist(err) {
			return nil, err
		}
		if err := yaml.Unmarshal(b, &l); err != nil {
			return nil, fmt.Errorf("the terms that must not enter hub %s cannot be read: correct block.yaml on %s in %s: %w", h.Name, h.Branch, shownAddress(h.Git), err)
		}
	}
	p := filepath.Join(h.Root(), "block.yaml")
	b, err := os.ReadFile(p)
	if err != nil && !os.IsNotExist(err) {
		return nil, err
	}
	var folder []string
	if err := yaml.Unmarshal(b, &folder); err != nil {
		return nil, fmt.Errorf("the terms that must not enter the hub cannot be read: correct %s: %w", p, err)
	}
	for _, term := range folder {
		l = appendUnique(l, term)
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
