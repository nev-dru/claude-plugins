package main

import (
	"bytes"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const ospreyHubMD = "---\nhub: osprey\nnotes:\n  decision: {folder: decisions}\nexclude: [drafts/**]\n---\n# Osprey\n"

// lateHub is a team hub and an editable git hub osprey that had no HUB.md when it was added. It returns the clone a
// teammate pushes from.
func lateHub(t *testing.T) string {
	t.Helper()
	syncHome(t, &Hub{Name: "team", Path: t.TempDir(), Visibility: "team", Format: "plain"})
	url, work := gitOrigin(t, map[string]string{"decisions/a.md": "# A\n", "drafts/b.md": "# B\n"})
	hubDo(t, "add", url, "--name", "osprey", "--editable", "--visibility", "private")
	return work
}

func acceptDraft(t *testing.T, hubMD string) {
	t.Helper()
	writeFile(t, filepath.Join(hubsDir(), "osprey.draft.HUB.md"), hubMD)
	hubDo(t, "draft", "osprey", "--accept")
}

// noticesOf is what the syncs in do tell the person.
func noticesOf(t *testing.T, do func()) string {
	t.Helper()
	var out bytes.Buffer
	noticeOut = &out
	defer func() { noticeOut = os.Stderr }()
	do()
	return out.String()
}

// hubSays is what ctx hub list prints below its table.
func hubSays(t *testing.T) string {
	t.Helper()
	var out bytes.Buffer
	hubOut = &out
	defer func() { hubOut = os.Stdout }()
	if err := hubCommand([]string{"list"}); err != nil {
		t.Fatal(err)
	}
	_, below, _ := strings.Cut(out.String(), "default hub:")
	return below
}

func hubErr(t *testing.T, args ...string) string {
	t.Helper()
	hubOut = io.Discard
	defer func() { hubOut = os.Stdout }()
	err := hubCommand(args)
	if err == nil {
		t.Fatalf("ctx hub %v: want an error", args)
	}
	return err.Error()
}

func TestAHubIsReadByItsOwnHubMDFromTheSyncThatBringsIt(t *testing.T) {
	for name, accepted := range map[string]bool{"kept as a draft": false, "with its draft accepted": true} {
		t.Run(name, func(t *testing.T) {
			work := lateHub(t)
			if accepted {
				acceptDraft(t, "---\nhub: osprey\n---\n")
			}
			if !indexKeys(t)["osprey:drafts/b.md"] {
				t.Fatal("nothing excludes the note yet, or this tests nothing")
			}
			pushFile(t, work, "HUB.md", ospreyHubMD)
			told := noticesOf(t, func() { syncOnly(t, true) })
			if keys := indexKeys(t); keys["osprey:drafts/b.md"] || !keys["osprey:decisions/a.md"] {
				t.Errorf("the file's exclude holds after one sync: %v", keys)
			}
			if !strings.Contains(told, "hub osprey now has its own HUB.md") || !strings.Contains(told, "notes can be filed there now") ||
				strings.Contains(told, "draft you accepted") != accepted {
				t.Errorf("the sync says so: %q", told)
			}
			hubDo(t, "default", "osprey")
			hs, _ := loadHubs()
			target, err := loadWriteTarget(findHub(hs, "osprey").resolved(), "")
			if _, ok := target.Kinds["decision"]; err != nil || !ok {
				t.Errorf("the hub takes the notes its file describes: %+v %v", target.Kinds, err)
			}
			if again := noticesOf(t, func() { syncOnly(t, true) }); again != "" {
				t.Errorf("it says so once: %q", again)
			}
		})
	}
}

func TestATermOnlyTheAcceptedDraftBlocksStaysBlocked(t *testing.T) {
	work := lateHub(t)
	acceptDraft(t, "---\nblock: ['(?i)project falcon', '(?i)heron deal']\n---\n")
	pushFile(t, work, "HUB.md", "---\nhub: osprey\nblock: ['(?i)heron deal']\n---\n")
	kept := "1 term still may not leave hub osprey"
	file := acceptedSpecPath("osprey")
	if told := noticesOf(t, func() { syncOnly(t, true) }); !strings.Contains(told, kept) || !strings.Contains(told, file) {
		t.Errorf("the sync names the term's file: %q", told)
	}
	syncOnly(t, true)
	if got, err := scanInto(t, "Project Falcon ships after the Heron deal"); got != "block:block-hub,block:block-hub" || err != nil {
		t.Errorf("each term stops the note once: %q %v", got, err)
	}
	if list := hubSays(t); !strings.Contains(list, kept) || !strings.Contains(list, file) || strings.Contains(strings.ToLower(list), "falcon") {
		t.Errorf("ctx hub list names the file and no term: %s", list)
	}
	// A new draft would take the place of the terms that still count.
	writeFile(t, filepath.Join(hubsDir(), "osprey.draft.HUB.md"), "---\nhub: osprey\n---\n")
	if why := hubErr(t, "draft", "osprey", "--accept"); !strings.Contains(why, "it has its own HUB.md") {
		t.Errorf("a draft is refused: %s", why)
	}
	hubDo(t, "set", "osprey", "format=plain")
	if got, err := scanInto(t, "Project Falcon ships"); got != "block:block-hub" || err != nil {
		t.Errorf("read as plain: %q %v", got, err)
	}

	if err := os.Remove(file); err != nil {
		t.Fatal(err)
	}
	if got, err := scanInto(t, "Project Falcon ships after the Heron deal"); got != "block:block-hub" || err != nil {
		t.Errorf("without the file the hub's own list counts: %q %v", got, err)
	}
	if list := hubSays(t); strings.Contains(list, "still may not leave") {
		t.Errorf("nothing is kept: %s", list)
	}
}

// The usual end of a draft: the person puts it into the hub, and from then on the hub's owners decide.
func TestAnAcceptedDraftGoesWhenTheHubHoldsItsTerms(t *testing.T) {
	work := lateHub(t)
	acceptDraft(t, falconHubMD)
	pushFile(t, work, "HUB.md", falconHubMD)
	syncOnly(t, true)
	if fileExists(acceptedSpecPath("osprey")) {
		t.Error("the draft adds nothing and must go")
	}
	if got, err := scanInto(t, "Project Falcon ships"); got != "block:block-hub" || err != nil {
		t.Errorf("%q %v", got, err)
	}
	pushFile(t, work, "HUB.md", "---\nhub: osprey\n---\n")
	syncOnly(t, true)
	if got, err := scanInto(t, "Project Falcon ships"); got != "" || err != nil {
		t.Errorf("its owners took the term off the list: %q %v", got, err)
	}
}

func TestAnAcceptedDraftStaysWhileTheHubsListCannotBeRead(t *testing.T) {
	work := lateHub(t)
	acceptDraft(t, falconHubMD)
	pushFile(t, work, "HUB.md", "---\nblock: heron\n---\n")
	syncOnly(t, true)
	if _, err := scanInto(t, "The roadmap is ready"); err == nil || !strings.Contains(err.Error(), "correct HUB.md") {
		t.Errorf("the scan refuses: %v", err)
	}
	pushFile(t, work, "HUB.md", "---\nblock: [heron]\n---\n")
	syncOnly(t, true)
	if got, err := scanInto(t, "Project Falcon ships"); got != "block:block-hub" || err != nil {
		t.Errorf("once it is corrected, the draft's own term is still there: %q %v", got, err)
	}
}

func TestAHubReadOtherwiseIsToldOfItsHubMD(t *testing.T) {
	for _, c := range []struct {
		name, format, hubMD string
		told                bool
	}{
		{"set to plain", "plain", "---\nhub: osprey\n---\n", true},
		{"the older team layout, and the file says where notes go", "builtin:ctx-agent", ospreyHubMD, true},
		{"the older team layout, and the file holds only a rule", "builtin:ctx-agent", "---\npublish: request\n---\n", false},
	} {
		t.Run(c.name, func(t *testing.T) {
			work := lateHub(t)
			hubDo(t, "set", "osprey", "format="+c.format)
			if list := hubSays(t); strings.Contains(list, "osprey") {
				t.Fatalf("nothing to say without a HUB.md: %s", list)
			}
			pushFile(t, work, "HUB.md", c.hubMD)
			syncOnly(t, true)
			hs, _ := loadHubs()
			if got := findHub(hs, "osprey").Format; got != c.format {
				t.Errorf("the person's format stays: %s", got)
			}
			if list := hubSays(t); strings.Contains(list, "ctx hub set osprey format=hub") != c.told {
				t.Errorf("ctx hub list, told %v: %s", c.told, list)
			}
			if c.format == "plain" {
				if why := hubErr(t, "default", "osprey"); !strings.Contains(why, "ctx hub set osprey format=hub") {
					t.Errorf("the refusal says how to use the file: %s", why)
				}
			}
			hubDo(t, "set", "osprey", "format=hub")
			if list := hubSays(t); strings.Contains(list, "format=hub") {
				t.Errorf("done: %s", list)
			}
		})
	}
}

// A HUB.md the person writes into a folder of their own is there before any sync has looked.
func TestAHubMDWrittenByHandAsksForASync(t *testing.T) {
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, "a.md"), "# A\n")
	syncHome(t)
	hubDo(t, "add", dir, "--name", "osprey", "--editable")
	writeFile(t, filepath.Join(dir, "HUB.md"), ospreyHubMD)
	if why := hubErr(t, "default", "osprey"); !strings.Contains(why, "run ctx sync") {
		t.Errorf("%s", why)
	}
	syncOnly(t, false)
	hubDo(t, "default", "osprey")
}

// The fetch of one sync can take minutes, and the person can change the registry meanwhile.
func TestASwitchKeepsWhatThePersonChangedMeanwhile(t *testing.T) {
	work := lateHub(t)
	pushFile(t, work, "HUB.md", ospreyHubMD)
	hs, _ := loadHubs()
	before := findHub(hs, "osprey").resolved()
	if st := fetchHub(before); st != "ok" {
		t.Fatal(st)
	}
	h := findHub(hs, "osprey")
	h.Confirm = "every-change"
	if err := saveHubs(append(hs, &Hub{Name: "kestrel", Path: t.TempDir(), Format: "plain"})); err != nil {
		t.Fatal(err)
	}
	if got, err := adoptOwnSpec(before); err != nil || got.Format != "hub" {
		t.Fatalf("%+v %v", got, err)
	}
	hs, _ = loadHubs()
	if h := findHub(hs, "osprey"); h.Format != "hub" || h.Confirm != "every-change" || findHub(hs, "kestrel") == nil {
		t.Errorf("the person's changes are lost: %+v", h)
	}
	h, before.Format = findHub(hs, "osprey"), "draft"
	h.Format = "plain"
	if err := saveHubs(hs); err != nil {
		t.Fatal(err)
	}
	if got, err := adoptOwnSpec(before); err != nil || got.Format != "plain" {
		t.Errorf("a format the person set meanwhile wins: %+v %v", got, err)
	}
}
