package main

import (
	"fmt"
	"sort"
	"strings"
	"unicode/utf8"
)

// hiddenRule names the scan rule a character falls under when a reader sees nothing where it stands, "" for
// every other character. after is the character before it.
func hiddenRule(r, after rune) string {
	switch {
	case r >= 0x200B && r <= 0x200D, r >= 0x2060 && r <= 0x2064, r == 0x180E, r == 0xFEFF:
		return "zero-width"
	case r == 0x061C, r == 0x200E, r == 0x200F, r >= 0x202A && r <= 0x202E, r >= 0x2066 && r <= 0x2069:
		return "bidi-control"
	case r >= 0xE0000 && r <= 0xE007F:
		return "unicode-tag"
	case isVariationSelector(r) && isVariationSelector(after):
		// One selector picks how the character before it is drawn, as in ⚠️. The ones after it draw nothing,
		// and a chain of them can spell out any text.
		return "zero-width"
	}
	return ""
}

func isVariationSelector(r rune) bool {
	return r >= 0xFE00 && r <= 0xFE0F || r >= 0xE0100 && r <= 0xE01EF
}

// hiddenRun is an unbroken stretch of hidden characters under one rule.
type hiddenRun struct{ Rule, Text string }

// splitHidden parts a text into what a reader sees and the hidden runs it held, in order. Bytes that are not
// valid UTF-8 stay as they are.
func splitHidden(text string) (string, []hiddenRun) {
	var seen strings.Builder
	var runs []hiddenRun
	open := false // the previous character was hidden, so one more under the same rule extends its run
	after := rune(0)
	for i := 0; i < len(text); {
		r, size := utf8.DecodeRuneInString(text[i:])
		part, rule := text[i:i+size], hiddenRule(r, after)
		switch {
		case rule == "":
			seen.WriteString(part)
		case open && runs[len(runs)-1].Rule == rule:
			runs[len(runs)-1].Text += part
		default:
			runs = append(runs, hiddenRun{rule, part})
		}
		open, after = rule != "", r
		i += size
	}
	if len(runs) == 0 {
		return text, nil
	}
	return seen.String(), runs
}

func withoutHidden(text string) string {
	seen, _ := splitHidden(text)
	return seen
}

// hiddenHits is one hit per distinct hidden run. text is what will be written; values are frontmatter values as a
// reader of the note gets them, because YAML can spell a hidden character with a visible escape ("\u200b").
func hiddenHits(where, text string, values []string) []Hit {
	var out []Hit
	have := map[string]bool{}
	for _, t := range append([]string{text}, values...) {
		_, runs := splitHidden(t)
		for _, r := range runs {
			h := newHit("hidden", r.Rule, where, text, r.Text)
			if have[h.Fingerprint] {
				continue
			}
			have[h.Fingerprint] = true
			h.Excerpt = codePoints(r.Text)
			out = append(out, h)
		}
	}
	return out
}

// codePoints spells hidden characters out by number, since printing them would show nothing.
func codePoints(s string) string {
	r := []rune(s)
	var parts []string
	for _, c := range r[:min(len(r), 3)] {
		parts = append(parts, fmt.Sprintf("U+%04X", c))
	}
	out := strings.Join(parts, " ")
	if len(r) > 3 {
		out += fmt.Sprintf(" … %d characters", len(r))
	}
	return out
}

// frontmatterValues lists every string a note's frontmatter holds, decoded; nil when it has none.
func frontmatterValues(content string) []string {
	fm, _, ok := parseFrontmatter(content)
	if !ok {
		return nil
	}
	var out []string
	var walk func(v any)
	walk = func(v any) {
		switch v := v.(type) {
		case string:
			out = append(out, v)
		case []any:
			for _, x := range v {
				walk(x)
			}
		case map[string]any:
			keys := make([]string, 0, len(v))
			for k := range v {
				keys = append(keys, k)
			}
			sort.Strings(keys)
			for _, k := range keys {
				out = append(out, k)
				walk(v[k])
			}
		}
	}
	walk(fm)
	return out
}

var hiddenNames = map[string]string{"zero-width": "zero-width", "bidi-control": "bidirectional control", "unicode-tag": "Unicode tag"}

// markHidden takes the hidden characters out of everything a card, a pointer or ctx get prints of a note, and
// records in Hidden what was there. Every hub's notes pass through it on their way into the index, however they
// reached the hub. Path keeps its characters: it has to open the file.
func markHidden(n Note) Note {
	n.copyBody = bodyHash(n.Body) // a copy stamp was made over the body as written
	var found []string
	strip := func(place string, fields ...*string) {
		count := map[string]int{}
		for _, f := range fields {
			seen, runs := splitHidden(*f)
			*f = seen
			for _, r := range runs {
				count[r.Rule] += utf8.RuneCountInString(r.Text)
			}
		}
		for _, rule := range []string{"zero-width", "bidi-control", "unicode-tag"} {
			if count[rule] > 0 {
				found = append(found, fmt.Sprintf("%d %s in the %s", count[rule], hiddenNames[rule], place))
			}
		}
	}
	strip("title", &n.Title)
	strip("summary", &n.Summary)
	strip("body", &n.Body)
	n.AppliesTo = append([]string{}, n.AppliesTo...)
	props := []*string{&n.ID, &n.Kind, &n.Scope, &n.Display, &n.Date, &n.Updated}
	for i := range n.AppliesTo {
		props = append(props, &n.AppliesTo[i])
	}
	strip("file name or properties", props...)
	n.SupersededBy = withoutHidden(n.SupersededBy)
	if len(n.Links) > 0 {
		links := make([]Link, len(n.Links))
		for i, l := range n.Links {
			links[i] = Link{Src: withoutHidden(l.Src), Dst: withoutHidden(l.Dst), Type: l.Type}
		}
		n.Links = links
	}
	n.Hidden = strings.Join(found, ", ")
	return n
}
