package main

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const redraftMD = "---\nhub: osprey\nnotes:\n  decision: {folder: decisions}\nblock: ['(?i)project falcon']\nexclude: [inbox/**]\n---\n# Osprey\n"

// redraftHub is a team hub and a folder osprey without a HUB.md whose draft, redraftMD, the person accepted. It returns
// the folder and the paths of a new draft and the accepted one.
func redraftHub(t *testing.T) (dir, draft, accepted string) {
	t.Helper()
	dir = t.TempDir()
	writeFile(t, filepath.Join(dir, "decisions", "a.md"), "# A\n")
	syncHome(t, &Hub{Name: "team", Path: t.TempDir(), Visibility: "team", Format: "plain"})
	hubDo(t, "add", dir, "--name", "osprey")
	acceptDraft(t, redraftMD)
	return dir, filepath.Join(hubsDir(), "osprey.draft.HUB.md"), acceptedSpecPath("osprey")
}

func shownDraft(t *testing.T) string {
	t.Helper()
	var out bytes.Buffer
	hubOut = &out
	defer func() { hubOut = os.Stdout }()
	if err := hubCommand([]string{"draft", "osprey"}); err != nil {
		t.Fatal(err)
	}
	return out.String()
}

func falconIsBlocked(t *testing.T, want bool) {
	t.Helper()
	hits := ""
	if want {
		hits = "block:block-hub"
	}
	if got, err := scanInto(t, "Project Falcon ships"); got != hits || err != nil {
		t.Errorf("blocked, want %v: %q %v", want, got, err)
	}
}

func TestANewDraftStartsFromTheAcceptedOne(t *testing.T) {
	dir, draft, accepted := redraftHub(t)
	writeFile(t, filepath.Join(dir, "research", "deep", "r.md"), "# R\n")
	writeFile(t, filepath.Join(dir, "inbox", "i.md"), "# I\n")
	shown := shownDraft(t)
	if !strings.Contains(shown, draft+"\n\n"+redraftMD) || !strings.Contains(shown, "copied from "+accepted) {
		t.Errorf("it shows the accepted draft and says so:\n%s", shown)
	}
	if !strings.Contains(shown, "this draft does not describe: research/deep\n") {
		t.Errorf("it names the folder added since, and none that the draft describes or excludes:\n%s", shown)
	}
	if strings.Contains(shown, "⚠") {
		t.Errorf("no term would be lost:\n%s", shown)
	}
	hubDo(t, "draft", "osprey", "--accept")
	falconIsBlocked(t, true)
	if keys := indexKeys(t); keys["osprey:inbox/i.md"] || !keys["osprey:research/deep/r.md"] {
		t.Errorf("the person's exclude still holds: %v", keys)
	}
	hubDo(t, "draft", "osprey", "--accept")
	falconIsBlocked(t, true)
}

// A draft without the terms can be waiting already: a sample from an older ctx, or a copy made before the person added a
// term to the accepted draft.
func TestADraftThatLosesBlockedTermsIsNotAccepted(t *testing.T) {
	_, draft, accepted := redraftHub(t)
	writeFile(t, draft, "---\nhub: osprey\n---\n")
	why := hubErr(t, "draft", "osprey", "--accept")
	for name, said := range map[string]string{"the refusal": why, "the draft as shown": shownDraft(t)} {
		if !strings.Contains(said, accepted+", blocks 1 term that this one does not") || !strings.Contains(said, "block: in "+draft) ||
			strings.Contains(strings.ToLower(said), "falcon") {
			t.Errorf("%s names the number and both files, and no term:\n%s", name, said)
		}
	}
	if b, _ := os.ReadFile(accepted); string(b) != redraftMD || !fileExists(draft) {
		t.Errorf("nothing is replaced: %s", b)
	}
	falconIsBlocked(t, true)

	writeFile(t, draft, "---\nhub: osprey\nblock: [heron, '(?i)project falcon']\n---\n")
	hubDo(t, "draft", "osprey", "--accept")
	falconIsBlocked(t, true)

	writeFile(t, draft, "---\nhub: osprey\nblock: [heron]\n---\n")
	writeFile(t, accepted, "---\nhub: osprey\nblock: [heron]\n---\n")
	hubDo(t, "draft", "osprey", "--accept")
	falconIsBlocked(t, false)
}

// The terms count in every format, so a hub set to another format since has them to lose too.
func TestADraftForAHubSetToPlainKeepsTheAcceptedTerms(t *testing.T) {
	_, draft, _ := redraftHub(t)
	hubDo(t, "set", "osprey", "format=plain")
	writeFile(t, draft, "---\nhub: osprey\n---\n")
	hubErr(t, "draft", "osprey", "--accept")
	os.Remove(draft)
	hubDo(t, "draft", "osprey", "--accept")
	falconIsBlocked(t, true)
}

func TestADraftIsNotAcceptedWhileTheAcceptedListCannotBeRead(t *testing.T) {
	_, draft, accepted := redraftHub(t)
	writeFile(t, accepted, "---\nblock: heron\n---\n")
	writeFile(t, draft, "---\nhub: osprey\n---\n")
	if why := hubErr(t, "draft", "osprey", "--accept"); !strings.Contains(why, "correct "+accepted) {
		t.Errorf("the refusal names the file: %s", why)
	}
	if shown := shownDraft(t); !strings.Contains(shown, "correct "+accepted) {
		t.Errorf("so does the draft as shown:\n%s", shown)
	}
}

func TestADraftIsSampledOnceTheAcceptedOneIsGone(t *testing.T) {
	_, _, accepted := redraftHub(t)
	if err := os.Remove(accepted); err != nil {
		t.Fatal(err)
	}
	if shown := shownDraft(t); !strings.Contains(shown, `decision: { folder: "decisions"`) || !strings.HasSuffix(shown, "where new notes go.\n") {
		t.Errorf("a first draft again, with nothing said below it:\n%s", shown)
	}
}
