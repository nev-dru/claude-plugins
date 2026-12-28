package main

import (
	"math/rand"
	"regexp"
	"regexp/syntax"
	"strings"
	"testing"

	leakrules "github.com/betterleaks/betterleaks/config"
)

const (
	lowerHex = "0123456789abcdef"
	letters  = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
	alnum    = letters + "0123456789"
)

func randomText(r *rand.Rand, n int, abc string) string {
	b := make([]byte, n)
	for i := range b {
		b[i] = abc[r.Intn(len(abc))]
	}
	return string(b)
}

// afterKey is what a note can hold right after a key.
var afterKey = []string{"", "\n", " in staging", ", never the old one", ",npm", ". Then deploy", ".", ").", ")", "]", "}", ">", ": it expired", "!", "?", "**", "|", "…", "—", "”", "’"}

func privateScan(t *testing.T, text string) []Hit {
	t.Helper()
	hits, err := newScanTarget(Hub{Name: "personal", Visibility: "private"}, nil, nil).scan("note.md", text)
	if err != nil {
		t.Fatal(err)
	}
	return hits
}

// Each shape is put together at run time, so no real-looking key is committed.
func TestKeyBeforePunctuation(t *testing.T) {
	r := rand.New(rand.NewSource(46))
	azureIDs := "azure_tenant_id=72f988bf-86f1-41af-91ab-2d7cd011db47\nazure_client_id=f47ac10b-58cc-4372-a567-0e02b2c3d479\n"
	for _, c := range []struct{ rule, before, key string }{
		{"stripe-access-token", "use ", "sk_" + "live_" + randomText(r, 24, alnum)},
		{"npm-access-token", "use ", "np" + "m_" + randomText(r, 36, alnum)},
		{"github-pat", "use ", fakeGitHubToken(46)},
		{"gitlab-pat", "use ", "gl" + "pat-" + randomText(r, 20, alnum)},
		{"slack-bot-token", "use ", "xo" + "xb-" + randomText(r, 12, "123456789") + "-" + randomText(r, 12, "123456789") + "-" + randomText(r, 24, alnum)},
		{"anthropic-api-key", "use ", "sk-" + "ant-api03-" + randomText(r, 93, alnum) + "AA"},
		{"openai-api-key", "use ", "sk-" + "proj-" + randomText(r, 74, alnum) + "T3Blbk" + "FJ" + randomText(r, 74, alnum)},
		{"gcp-api-key", "use ", "AI" + "za" + randomText(r, 35, alnum)},
		{"huggingface-access-token", "use ", "h" + "f_" + randomText(r, 34, letters)},
		{"digitalocean-pat", "use ", "do" + "p_v1_" + randomText(r, 64, lowerHex)},
		{"databricks-api-token", "use ", "da" + "pi" + randomText(r, 32, lowerHex)},
		{"sendgrid-api-token", "use ", "S" + "G." + randomText(r, 66, alnum)},
		{"generic-api-key", "ORBIT_API_KEY=", randomText(r, 32, alnum)},
		{"azure-ad-client-secret", azureIDs + "use ", randomText(r, 3, alnum) + "8Q~" + randomText(r, 34, alnum)},
		{"curl-auth-user", "run curl https://orbit.internal/v1 -u ", `"robin:` + randomText(r, 20, alnum) + `"`},
	} {
		for _, after := range afterKey {
			named := false
			for _, h := range privateScan(t, c.before+c.key+after) {
				named = named || h.Rule == c.rule && strings.Contains(c.key, strings.TrimSuffix(h.Match, "."))
			}
			if !named {
				t.Errorf("%s is missed before %q", c.rule, after)
			}
		}
	}
}

// endOfKey is what a pattern takes after the key, such as the \n a string in code holds. Left on, it would end the key
// before the mark under test does.
var endOfKey = regexp.MustCompile("(?i:\\\\[nr]|[\\s;'\"`\\\\])+$")

// Every rule of the installed Betterleaks, with a key made from the rule's own pattern: what is a hit at the end of the
// text is one before a comma, a full stop and a closing bracket.
func TestEveryRuleBeforePunctuation(t *testing.T) {
	cfg, err := leakrules.Default()
	if err != nil {
		t.Fatal(err)
	}
	named := func(rule, text string) bool {
		for _, h := range privateScan(t, text) {
			if h.Rule == rule {
				return true
			}
		}
		return false
	}
	tried := 0
	for _, id := range cfg.OrderedRules {
		if cfg.Rules[id].Regex == nil {
			continue
		}
		re, err := syntax.Parse(cfg.Rules[id].Regex.String(), syntax.Perl)
		if err != nil {
			t.Fatal(err)
		}
		r, key, found := rand.New(rand.NewSource(1)), "", false
		for try := 0; try < 40 && !found; try++ { // a filter drops some, such as one that holds a word
			key = endOfKey.ReplaceAllString(matching(r, re), "")
			found = named(id, "use "+key)
		}
		if !found { // a rule that needs a second value close by, or whose pattern this simple generator cannot fill
			continue
		}
		tried++
		for _, after := range []string{", never", ". Then", ".", ")", "]", "}"} {
			if !named(id, "use "+key+after) {
				t.Errorf("%s is missed before %q", id, after)
			}
		}
	}
	if tried < 300 {
		t.Errorf("only %d rules were tried", tried)
	}
}

// matching writes a text that re matches.
func matching(r *rand.Rand, re *syntax.Regexp) string {
	switch re.Op {
	case syntax.OpLiteral:
		return string(re.Rune)
	case syntax.OpCharClass:
		var abc string
		for c := '!'; c <= '~'; c++ {
			for i := 0; i < len(re.Rune); i += 2 {
				if re.Rune[i] <= c && c <= re.Rune[i+1] {
					abc += string(c)
				}
			}
		}
		if plain := strings.Map(func(c rune) rune {
			if strings.ContainsRune(alnum, c) {
				return c
			}
			return -1
		}, abc); plain != "" {
			abc = plain
		}
		if abc == "" {
			return " "
		}
		return randomText(r, 1, abc)
	case syntax.OpAnyChar, syntax.OpAnyCharNotNL:
		return " "
	case syntax.OpAlternate:
		return matching(r, re.Sub[r.Intn(len(re.Sub))])
	}
	n := 1
	switch re.Op {
	case syntax.OpStar, syntax.OpQuest:
		n = 0
	case syntax.OpRepeat:
		n = max(re.Min, min(re.Max, 24)) // long enough to look random where the pattern lets it
	}
	var b strings.Builder
	for range n {
		for _, sub := range re.Sub {
			b.WriteString(matching(r, sub))
		}
	}
	return b.String()
}

// A rule that ends a key in more places reads client_secret as the value of api_token here and goes on behind it.
func TestKeyAfterTwoNamesIsStillFound(t *testing.T) {
	key := randomText(rand.New(rand.NewSource(47)), 24, alnum)
	hits := privateScan(t, `setenv(api_token, client_secret, "`+key+`")`)
	if len(hits) != 1 || hits[0].Match != key {
		t.Fatalf("%+v", hits)
	}
}

func TestOneKeyIsOneHit(t *testing.T) {
	key := "sk_" + "live_" + randomText(rand.New(rand.NewSource(48)), 24, alnum)
	if hits := privateScan(t, "export KEY="+key+"\nuse "+key+", never the old one\n"); len(hits) != 1 || hits[0].Line != 1 {
		t.Fatalf("%+v", hits)
	}
}

func TestOrdinaryTextBeforePunctuationIsNoKey(t *testing.T) {
	r := rand.New(rand.NewSource(49))
	sha, sum := randomText(r, 40, lowerHex), randomText(r, 64, lowerHex)
	for _, text := range []string{
		"Fixed in " + sha + ", released the same day.",
		"The build (sha256:" + sum + ") is the one CI made.",
		"Entry 01M4B9ABCDEFGHJKMNPQRSTVW1, then 550e8400-e29b-41d4-a716-446655440000.",
		"assets/infracost-ico-" + sha[:32] + ".png is cached for a year.",
		"Set the key: retry_budget_seconds, then the token: session_refresh_window.",
		"Call verify(token, expected_signature_header), not compare(secret, stored_secret_value).",
		"The access: read-only, the credentials: none] and the auth: single-sign-on}.",
		"Read [the API key guide](https://docs.example.com/api-keys/rotate-every-90-days), step 3.",
	} {
		if hits := privateScan(t, text); len(hits) > 0 {
			t.Errorf("%q: %+v", text, hits)
		}
	}
}
