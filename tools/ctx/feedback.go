package main

import (
	"fmt"
	"regexp"
	"strings"
)

var verdicts = map[string]bool{"reused": true, "suspect": true, "wrong": true, "stale": true, "ignored": true}

var (
	ulidRe   = regexp.MustCompile(`^[0-9A-HJKMNP-TV-Z]{26}$`)
	sourceRe = regexp.MustCompile(`^source:[a-z0-9][a-z0-9-]*$`)
)

var keyRe = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{0,39}(/[^\s/]\S{0,199}|:\S{1,300})$`)

// isTarget: an entry key (hub/ID, hub:path), a bare entry id, or source:<name>.
func isTarget(t string) bool {
	if strings.HasPrefix(t, "source:") {
		return sourceRe.MatchString(t)
	}
	return ulidRe.MatchString(t) || keyRe.MatchString(t)
}

// feedbackRecord builds the log line for `ctx feedback`. "useful" is deliberately not a verdict:
// self-reported usefulness skews positive; usefulness is inferred from reuse instead. Targets are
// entry ids or declared sources, so a stray flag can never be scored.
func feedbackRecord(target, verdict, note string) (map[string]any, error) {
	if !isTarget(target) {
		return nil, fmt.Errorf("target %q is not an entry key, an entry id or source:<name>", target)
	}
	if verdict == "used" && sourceRe.MatchString(target) {
		// sources have no `ctx get`; the mod records a source being queried as "used"
		return map[string]any{"cmd": "feedback", "target": target, "verdict": verdict, "note": note}, nil
	}
	if !verdicts[verdict] {
		return nil, fmt.Errorf("unknown verdict %q (reused, suspect, wrong, stale, ignored)", verdict)
	}
	return map[string]any{"cmd": "feedback", "target": target, "verdict": verdict, "note": note}, nil
}
