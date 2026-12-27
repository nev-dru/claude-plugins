package main

import (
	"bytes"
	"encoding/json"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// blockHubs is a team hub and a private hub whose HUB.md is hubMD.
func blockHubs(t *testing.T, hubMD string) []Hub {
	t.Helper()
	syncHome(t)
	private := t.TempDir()
	writeFile(t, filepath.Join(private, "HUB.md"), hubMD)
	return []Hub{
		{Name: "team", Format: "hub", Visibility: "team", Mode: "editable", Path: t.TempDir()},
		{Name: "osprey", Format: "hub", Visibility: "private", Mode: "editable", Path: private},
	}
}

// A HUB.md with one mistake still says which terms must not leave its hub.
func TestAMistakeInAnotherLineKeepsTheBlockList(t *testing.T) {
	list := "block:\n  - '(?i)project falcon'\n  - '(?i)heron deal'\n"
	for name, hubMD := range map[string]string{
		"a bracket left open above":        "---\nhub: osprey\naudience: [human\n" + list + "---\n# Osprey\n",
		"a bracket left open below":        "---\nhub: osprey\n" + list + "audience: [human\n---\n",
		"a quote left open above":          "---\ndescription: \"Osprey notes\naudience: human\n" + list + "---\n",
		"a value ctx does not know":        "---\naudience: everyone\n" + list + "---\n",
		"a duration ctx cannot read":       "---\n" + list + "stale_after: {default: 3 weeks}\n---\n",
		"text where a list belongs":        "---\napplies_to: repo:osprey\n" + list + "---\n",
		"the same key twice":               "---\nhub: osprey\nhub: osprey\n" + list + "---\n",
		"Windows line ends":                strings.ReplaceAll("---\nhub: osprey\n"+list+"---\n# Osprey\n", "\n", "\r\n"),
		"old Mac line ends":                strings.ReplaceAll("---\nhub: osprey\n"+list+"---\n", "\n", "\r"),
		"a byte order mark":                "\ufeff---\nhub: osprey\n" + list + "---\n",
		"other lists around it":            "---\naudience: [human\nowners:\n  - robin\n" + list + "exclude:\n- drafts/**\n- old/**\n---\n",
		"a list in brackets":               "---\naudience: [human\nblock: ['(?i)project falcon', '(?i)heron deal'] # ours\n---\n",
		"a list on several lines":          "---\naudience: [human\nblock: ['(?i)project falcon',\n  '(?i)heron deal']\n---\n",
		"a quoted key, blanks and remarks": "---\naudience: [human\n# block: nothing yet\n\"block\":\n\n# ours\n- '(?i)project falcon'\n\n- '(?i)heron deal'\n---\n",
	} {
		t.Run(name, func(t *testing.T) {
			hubs := blockHubs(t, hubMD)
			if _, err := parseHubSpec(hubMD); err == nil {
				t.Fatal("the file must not parse, or this tests nothing")
			}
			hits, err := newScanTarget(hubs[0], hubs, nil).scan("x.md", "Project Falcon ships after the Heron deal")
			if got := hitChecks(hits); err != nil || got != "block:block-hub,block:block-hub" {
				t.Fatalf("both terms stop the note: %q %v", got, err)
			}
			if hits, err := newScanTarget(hubs[0], hubs, nil).scan("x.md", "The roadmap is ready"); err != nil || len(hits) != 0 {
				t.Fatalf("a note without them passes: %+v %v", hits, err)
			}
		})
	}
}

// Where the mistake may have cut the list short, nothing goes to a team hub, and the refusal names the file and the
// line but no term.
func TestABlockListThatCannotBeReadRefusesTheScan(t *testing.T) {
	for _, c := range []struct{ name, hubMD, where string }{
		{"the list's own bracket is open", "---\nblock: ['(?i)project falcon'\naudience: human\n---\n", "line 2"},
		{"text in place of a list", "---\nhub: osprey\nblock: falcon\n---\n", "line 3"},
		{"a name YAML takes for an alias", "---\nblock: [*falcon]\n---\n", "line 2"},
		{"an item without its space", "---\nblock:\n- heron\n-falcon\naudience: human\n---\n", "line 2"},
		{"an item that reads as a key", "---\nblock:\n  - heron\n  - project falcon: the merger\n---\n", "line 2"},
		{"a key put into the middle of the list", "---\nblock:\n  - heron\naudience: human\n  - falcon\n---\n", "line 5"},
		{"the key is indented", "---\nhub: osprey\n block: [falcon]\n---\n", "line 3"},
		{"the key is under another one", "---\nnotes:\n  block: [falcon]\n---\n", "line 3"},
		{"the whole block in braces", "---\n{hub: osprey, block: [falcon]\n---\n", "line 2"},
		{"the key is joined to the line above", "---\nhub: ospreyblock:\n  - falcon\n---\n", "line 2"},
		{"two lists", "---\nblock: [heron]\nblock: [falcon]\n---\n", "lines 2 and 3"},
		{"an unsettled merge", "---\nblock:\n<<<<<<< HEAD\n  - heron\n=======\n  - falcon\n>>>>>>> theirs\n---\n", "line 2"},
		{"the opening line is gone", "hub: osprey\nblock: [falcon]\n---\n# Osprey\n", "line 2"},
		{"text above the opening line", "Osprey\n---\nblock: [falcon]\n---\n", "line 3"},
		{"the closing line is gone", "---\nhub: osprey\nblock: [falcon]\n\n# Osprey\n", "line 3"},
		{"a closing line too early", "---\naudience: [human\n---\nblock: [falcon]\n---\n", "line 4"},
		{"the list's key is gone", "---\nhub: osprey\n- falcon\n---\n", "line 3"},
		{"UTF-16", "-\x00-\x00-\x00\n\x00b\x00l\x00o\x00c\x00k\x00:\x00 \x00f\x00", "UTF-8"},
	} {
		t.Run(c.name, func(t *testing.T) {
			hubs := blockHubs(t, c.hubMD)
			hits, err := newScanTarget(hubs[0], hubs, nil).scan("x.md", "The roadmap is ready")
			if err == nil {
				t.Fatalf("the scan must refuse: %+v", hits)
			}
			for _, want := range []string{"osprey", filepath.Join(hubs[1].Path, "HUB.md"), c.where} {
				if !strings.Contains(err.Error(), want) {
					t.Errorf("the refusal names %q: %v", want, err)
				}
			}
			if strings.Contains(err.Error(), "falcon") {
				t.Errorf("the refusal shows a private term: %v", err)
			}
			own := newScanTarget(hubs[1], hubs, nil)
			if _, err := own.scan("x.md", "The roadmap is ready"); err != nil {
				t.Errorf("a note into the private hub itself is not refused: %v", err)
			}
		})
	}
}

func TestAHubMDThatCannotBeOpenedRefusesTheScan(t *testing.T) {
	hubs := blockHubs(t, "")
	file := filepath.Join(hubs[1].Path, "HUB.md")
	if err := os.Remove(file); err != nil {
		t.Fatal(err)
	}
	if _, err := newScanTarget(hubs[0], hubs, nil).scan("x.md", "text"); err != nil {
		t.Fatalf("a hub without a HUB.md blocks nothing: %v", err)
	}
	if err := os.Mkdir(file, 0o755); err != nil { // refused for every user, unlike a file without read permission
		t.Fatal(err)
	}
	if _, err := newScanTarget(hubs[0], hubs, nil).scan("x.md", "text"); err == nil || !strings.Contains(err.Error(), file) {
		t.Fatalf("the refusal names the file: %v", err)
	}
}

func TestAHubThatBlocksNothingRefusesNothing(t *testing.T) {
	for name, hubMD := range map[string]string{
		"a mistake and no list": "---\nhub: osprey\naudience: [human\n---\n",
		"an empty list":         "---\naudience: [human\nblock:\nowners: [robin]\n---\n",
		"plain markdown":        "# Osprey\n\nWhat we block: nothing yet.\n\n- one\n- two\n",
		"no closing line":       "---\nhub: osprey\n\n# Osprey\n\nText.\n- one\n",
	} {
		t.Run(name, func(t *testing.T) {
			hubs := blockHubs(t, hubMD)
			if hits, err := newScanTarget(hubs[0], hubs, nil).scan("x.md", "Project Falcon ships"); err != nil || len(hits) != 0 {
				t.Fatalf("%+v %v", hits, err)
			}
		})
	}
}

func TestEveryUnreadableListIsNamedAtOnce(t *testing.T) {
	hubs := blockHubs(t, "---\nblock: osprey-term\n---\n")
	hubs = append(hubs, Hub{Name: "kestrel", Format: "hub", Visibility: "team", Git: "https://robin:secret@git.example.com/kestrel.git"})
	writeFile(t, filepath.Join(hubs[2].Root(), "HUB.md"), "---\nblock: kestrel-term\n---\n")
	_, err := newScanTarget(hubs[0], hubs, nil).scan("x.md", "text")
	if err == nil {
		t.Fatal("the scan must refuse")
	}
	for _, want := range []string{"hub osprey", "hub kestrel", "HUB.md in https://git.example.com/kestrel.git"} {
		if !strings.Contains(err.Error(), want) {
			t.Errorf("want %q in: %v", want, err)
		}
	}
	if strings.Contains(err.Error(), "secret") {
		t.Errorf("the address shows its password: %v", err)
	}
}

// The commands a share runs: ctx scan answers with a status, ctx place apply writes nothing, ctx hub list names the file.
func TestAShareStopsWhenABlockListCannotBeRead(t *testing.T) {
	fx := newApplyFx(t)
	hubMD := filepath.Join(fx.orbitDir, "HUB.md")
	note := filepath.Join(t.TempDir(), "note.md")
	writeFile(t, note, "Project Falcon ships on Friday.\n")
	row := PlanRow{Key: "1", Op: "new", Copies: []PlanCopy{teamCopy("Release day", "Project Falcon ships on Friday.")}}
	if err := saveHubs([]*Hub{&fx.hubs[0], &fx.hubs[1]}); err != nil {
		t.Fatal(err)
	}
	var out bytes.Buffer
	scanOut, hubOut = &out, &out
	defer func() { scanOut, hubOut = os.Stdout, os.Stdout }()
	for _, c := range []struct {
		name, hubMD, refusal, listed string
		exit                         int
	}{
		{"a mistake in another line", "---\nhub: orbit\naudience: [human\nblock: ['(?i)project falcon']\n---\n", "block-hub", "", 1},
		{"a mistake in the list", "---\nhub: orbit\nblock: '(?i)project falcon'\n---\n", hubMD, hubMD, 2},
	} {
		t.Run(c.name, func(t *testing.T) {
			writeFile(t, hubMD, c.hubMD)
			if _, err := syncHubs(syncOpts{Force: true}); err != nil {
				t.Fatal(err)
			}
			out.Reset()
			exit, err := scanCommand([]string{"--hub", "team", note}, "")
			if exit != c.exit || (err != nil) != (c.exit == 2) {
				t.Errorf("ctx scan: exit %d, want %d: %v %s", exit, c.exit, err, out.String())
			}
			res := fx.apply(t, row)
			if len(res.Written) != 0 || len(res.Refused) != 1 || !strings.Contains(res.Refused[0].Reason, c.refusal) {
				t.Errorf("ctx place apply refuses the row, naming %s: %+v", c.refusal, res)
			}
			out.Reset()
			if err := hubCommand([]string{"list"}); err != nil {
				t.Fatal(err)
			}
			if warned := strings.Contains(out.String(), "⚠ writes into other team hubs are refused"); warned != (c.listed != "") || !strings.Contains(out.String(), c.listed) {
				t.Errorf("ctx hub list:\n%s", out.String())
			}
		})
	}
}

// scanInto runs ctx scan --hub team on text, as ctx-promote does, and returns the rules it hit.
func scanInto(t *testing.T, text string) (string, error) {
	t.Helper()
	note := filepath.Join(t.TempDir(), "note.md")
	writeFile(t, note, text+"\n")
	var out bytes.Buffer
	scanOut = &out
	defer func() { scanOut = os.Stdout }()
	exit, err := scanCommand([]string{"--hub", "team", note}, "")
	if (err != nil) != (exit == 2) {
		t.Fatalf("exit %d with error %v", exit, err)
	}
	var got struct{ Hits []Hit }
	if err == nil {
		if err := json.Unmarshal(out.Bytes(), &got); err != nil {
			t.Fatal(err)
		}
	}
	return hitChecks(got.Hits), err
}

func hubDo(t *testing.T, args ...string) {
	t.Helper()
	hubOut = io.Discard
	defer func() { hubOut = os.Stdout }()
	if err := hubCommand(args); err != nil {
		t.Fatalf("ctx hub %v: %v", args, err)
	}
}

// syncOnly syncs and builds no vectors, so no model runs.
func syncOnly(t *testing.T, fetch bool) {
	t.Helper()
	if _, err := syncHubs(syncOpts{Fetch: fetch, Wait: true, NoVectors: true}); err != nil {
		t.Fatal(err)
	}
}

const falconHubMD = "---\nhub: osprey\nblock: ['(?i)project falcon']\n---\n"

// A hub keeps the format it was added with, so its format does not say whether it has a HUB.md today.
func TestAHubMDThatArrivesAfterTheHubBlocksItsTerms(t *testing.T) {
	for _, c := range []struct {
		name  string
		files map[string]string
		after func(t *testing.T)
	}{
		{"kept as a draft", map[string]string{"a.md": "# A\n"}, func(*testing.T) {}},
		{"with its draft accepted", map[string]string{"a.md": "# A\n"}, func(t *testing.T) { hubDo(t, "draft", "osprey", "--accept") }},
		{"added as plain", map[string]string{"a.md": "# A\n"}, func(t *testing.T) { hubDo(t, "set", "osprey", "format=plain") }},
		{"in the older team layout", map[string]string{"kinds.yaml": "{}\n", "entries/a.md": "# A\n"}, func(*testing.T) {}},
	} {
		t.Run(c.name, func(t *testing.T) {
			syncHome(t, &Hub{Name: "team", Path: t.TempDir(), Visibility: "team", Format: "plain"})
			url, work := gitOrigin(t, c.files)
			hubDo(t, "add", url, "--name", "osprey")
			c.after(t)
			if got, err := scanInto(t, "Project Falcon ships"); got != "" || err != nil {
				t.Fatalf("nothing blocks the term yet: %q %v", got, err)
			}
			writeFile(t, filepath.Join(work, "HUB.md"), falconHubMD)
			gitIn(t, work, "add", ".")
			gitIn(t, work, "commit", "-qm", "hub")
			gitIn(t, work, "push", "-q", "origin", "HEAD:main")
			for _, when := range []string{"the sync that brings the file", "the next sync"} {
				syncOnly(t, true)
				if got, err := scanInto(t, "Project Falcon ships"); got != "block:block-hub" || err != nil {
					t.Errorf("after %s: %q %v", when, got, err)
				}
			}
			writeFile(t, filepath.Join(hubsDir(), "osprey", "HUB.md"), "---\nblock: falcon\n---\n")
			if _, err := scanInto(t, "The roadmap is ready"); err == nil || !strings.Contains(err.Error(), "hub osprey") || !strings.Contains(err.Error(), "HUB.md in "+url) {
				t.Errorf("a list that cannot be read refuses, naming the hub and the file: %v", err)
			}
		})
	}
}

func TestAnAcceptedDraftBlocksItsTerms(t *testing.T) {
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, "a.md"), "# A\n")
	syncHome(t, &Hub{Name: "team", Path: t.TempDir(), Visibility: "team", Format: "plain"})
	hubDo(t, "add", dir, "--name", "osprey")
	writeFile(t, filepath.Join(hubsDir(), "osprey.draft.HUB.md"), falconHubMD)
	hubDo(t, "draft", "osprey", "--accept")
	if got, err := scanInto(t, "Project Falcon ships"); got != "block:block-hub" || err != nil {
		t.Errorf("%q %v", got, err)
	}
	writeFile(t, filepath.Join(dir, "HUB.md"), "---\nblock: ['(?i)heron deal']\n---\n")
	if got, err := scanInto(t, "Project Falcon ships after the Heron deal"); got != "block:block-hub,block:block-hub" || err != nil {
		t.Errorf("until the next sync both lists hold: %q %v", got, err)
	}
	writeFile(t, filepath.Join(hubsDir(), "osprey.HUB.md"), "---\nblock: falcon\n---\n")
	if _, err := scanInto(t, "The roadmap is ready"); err == nil || !strings.Contains(err.Error(), "osprey.HUB.md") {
		t.Errorf("the refusal names the accepted draft: %v", err)
	}
}

// awayHub is a team hub and a hub osprey whose HUB.md is hubMD, synced once. It returns osprey's folder: the person's
// own, or ctx's clone of a repository that can no longer be reached.
func awayHub(t *testing.T, cloned bool, hubMD string) string {
	t.Helper()
	syncHome(t, &Hub{Name: "team", Path: t.TempDir(), Visibility: "team", Format: "plain"})
	files := map[string]string{"plan.md": "# Falcon plan\nThe merger closes before summer.\n", "HUB.md": hubMD}
	if cloned {
		url, _ := gitOrigin(t, files)
		hubDo(t, "add", url, "--name", "osprey")
		if err := os.RemoveAll(strings.TrimPrefix(url, "file://")); err != nil {
			t.Fatal(err)
		}
		return filepath.Join(hubsDir(), "osprey")
	}
	dir := filepath.Join(t.TempDir(), "osprey")
	for name, text := range files {
		writeFile(t, filepath.Join(dir, name), text)
	}
	hubDo(t, "add", dir, "--name", "osprey")
	return dir
}

func TestTheLastBlockListHoldsWhileTheFolderIsAway(t *testing.T) {
	for name, cloned := range map[string]bool{"a folder of the person's own": false, "a clone that cannot be fetched again": true} {
		t.Run(name, func(t *testing.T) {
			dir := awayHub(t, cloned, falconHubMD)
			if err := os.Rename(dir, dir+"-moved"); err != nil {
				t.Fatal(err)
			}
			check := func(when, want string) {
				t.Helper()
				if got, err := scanInto(t, "Project Falcon ships"); got != want || err != nil {
					t.Errorf("%s: %q %v", when, got, err)
				}
				if got, err := scanInto(t, "The roadmap is ready"); got != "" || err != nil {
					t.Errorf("%s, a note without the term: %q %v", when, got, err)
				}
			}
			check("before the next sync", "block:block-hub")
			syncOnly(t, true)
			syncOnly(t, false)
			if !indexKeys(t)["osprey:plan.md"] {
				t.Fatal("the hub's notes must still be searchable, or this tests nothing")
			}
			check("after it", "block:block-hub")

			if err := os.Rename(dir+"-moved", dir); err != nil {
				t.Fatal(err)
			}
			writeFile(t, filepath.Join(dir, "HUB.md"), "---\nhub: osprey\n---\n")
			syncOnly(t, false)
			if err := os.RemoveAll(dir); err != nil {
				t.Fatal(err)
			}
			after := ""
			if cloned { // the change is in ctx's clone alone, and the hub's branch still lists the term
				after = "block:block-hub"
			}
			check("back once without the term, then away again", after)
		})
	}
}

// A drive that is not mounted can leave its empty mount point behind.
func TestAnEmptyFolderKeepsTheListUntilItsNotesAreGone(t *testing.T) {
	dir := awayHub(t, false, falconHubMD)
	os.RemoveAll(dir)
	if err := os.Mkdir(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if got, err := scanInto(t, "Project Falcon ships"); got != "block:block-hub" || err != nil {
		t.Errorf("its notes are still searchable: %q %v", got, err)
	}
	syncOnly(t, false)
	if got, err := scanInto(t, "Project Falcon ships"); indexKeys(t)["osprey:plan.md"] || got != "" || err != nil {
		t.Errorf("the hub is empty now, and so is its list: %q %v", got, err)
	}
}

func TestAMissingFolderWithoutAReadableListRefusesTheScan(t *testing.T) {
	for _, c := range []struct {
		name, hubMD string
		cloned      bool
		lose        bool // ctx kept no copy: the folder went before a version of ctx that keeps one
		want        []string
	}{
		{"no list was kept", falconHubMD, false, true, []string{"bring the folder back and run ctx sync"}},
		{"no list was kept of a clone", falconHubMD, true, true, []string{"run ctx sync to clone it again"}},
		{"the last list was wrong", "---\nblock: falcon\n---\n", false, false, []string{"line 2", "bring the folder back and run ctx sync, then correct it"}},
	} {
		t.Run(c.name, func(t *testing.T) {
			dir := awayHub(t, c.cloned, c.hubMD)
			os.RemoveAll(dir)
			if c.lose {
				if err := os.Remove(syncedSpecPath("osprey")); err != nil {
					t.Fatal(err)
				}
			}
			syncOnly(t, true)
			_, err := scanInto(t, "The roadmap is ready")
			if err == nil {
				t.Fatal("the scan must refuse")
			}
			for _, want := range append(c.want, "hub osprey", dir, "ctx hub remove osprey") {
				if !strings.Contains(err.Error(), want) {
					t.Errorf("want %q in: %v", want, err)
				}
			}
			if strings.Contains(err.Error(), "falcon") {
				t.Errorf("the refusal shows a private term: %v", err)
			}
			hubDo(t, "remove", "osprey")
			if got, err := scanInto(t, "The roadmap is ready"); got != "" || err != nil {
				t.Errorf("after the hub is removed: %q %v", got, err)
			}
			if fileExists(syncedSpecPath("osprey")) {
				t.Error("removing the hub leaves its list behind")
			}
		})
	}
}

// The first scan after an update to a ctx that keeps lists can run before the first sync.
func TestAHubWithoutAHubMDRefusesNothingBeforeItsFirstSync(t *testing.T) {
	dir := awayHub(t, false, falconHubMD)
	os.Remove(filepath.Join(dir, "HUB.md"))
	os.Remove(syncedSpecPath("osprey"))
	if got, err := scanInto(t, "Project Falcon ships"); got != "" || err != nil {
		t.Errorf("%q %v", got, err)
	}
}

// A hubs.yaml copied from another computer can name folders this one never had.
func TestAFolderThatWasNeverThereRefusesNothing(t *testing.T) {
	syncHome(t, &Hub{Name: "team", Path: t.TempDir(), Visibility: "team", Format: "plain"},
		&Hub{Name: "osprey", Path: filepath.Join(t.TempDir(), "gone"), Format: "hub"})
	syncOnly(t, false)
	if got, err := scanInto(t, "Project Falcon ships"); got != "" || err != nil {
		t.Errorf("%q %v", got, err)
	}
}

// checkoutHub is a team hub and a git hub osprey without a HUB.md, whose host leaves file contents out of a clone when
// asked, as GitHub and GitLab do. osprey is read from a checkout of the person's own, or from ctx's clone. It returns
// the address, the clone a teammate pushes from and the hub's folder.
func checkoutHub(t *testing.T, managed bool) (url, work, dir string) {
	t.Helper()
	syncHome(t, &Hub{Name: "team", Path: t.TempDir(), Visibility: "team", Format: "plain"})
	url, work = gitOrigin(t, map[string]string{"plan.md": "# Plan\n"})
	gitIn(t, strings.TrimPrefix(url, "file://"), "config", "uploadpack.allowFilter", "true")
	if managed {
		hubDo(t, "add", url, "--name", "osprey")
		return url, work, filepath.Join(hubsDir(), "osprey")
	}
	dir = filepath.Join(t.TempDir(), "osprey")
	hubDo(t, "add", url, "--name", "osprey", "--path", dir)
	return url, work, dir
}

// cannotFollow are the ways a hub's folder is left as it is by a sync, with the state the sync reports.
var cannotFollow = []struct {
	name, state string
	managed     bool // ctx's own clone, not a checkout of the person's own
	leave       func(t *testing.T, dir string)
}{
	{"a checkout on another branch", "other-branch", false, onOtherBranch},
	{"a checkout with uncommitted changes", "dirty", false, withChanges},
	{"a checkout that has diverged", "diverged", false, withOwnCommit},
	{"a clone of ctx's own on another branch", "other-branch", true, onOtherBranch},
	{"a clone of ctx's own with changes", "dirty", true, withChanges},
	{"a clone of ctx's own that has diverged", "diverged", true, withOwnCommit},
}

func onOtherBranch(t *testing.T, dir string) { gitIn(t, dir, "switch", "-q", "-c", "idea") }
func withChanges(t *testing.T, dir string) {
	writeFile(t, filepath.Join(dir, "plan.md"), "# Plan\nMore.\n")
}
func withOwnCommit(t *testing.T, dir string) {
	gitIn(t, dir, "commit", "-q", "--allow-empty", "-m", "mine")
}

func TestTheListOnTheBranchHoldsWhenTheFolderCannotFollow(t *testing.T) {
	for _, c := range cannotFollow {
		t.Run(c.name, func(t *testing.T) {
			url, work, dir := checkoutHub(t, c.managed)
			c.leave(t, dir)
			check := func(when, want string) {
				t.Helper()
				if got, err := scanInto(t, "Project Falcon ships"); got != want || err != nil {
					t.Errorf("%s: %q %v", when, got, err)
				}
				if got, err := scanInto(t, "The roadmap is ready"); got != "" || err != nil {
					t.Errorf("%s, a note without the term: %q %v", when, got, err)
				}
			}
			pushFile(t, work, "HUB.md", falconHubMD)
			syncOnly(t, true)
			if got := hubStateOf(t, "osprey"); got != c.state || fileExists(filepath.Join(dir, "HUB.md")) {
				t.Fatalf("the sync must leave the folder alone, or this tests nothing: %s", got)
			}
			check("after the sync that fetches the file", "block:block-hub")

			pushFile(t, work, "HUB.md", "---\nhub: osprey\nblock: falcon\n---\n")
			syncOnly(t, true)
			_, err := scanInto(t, "The roadmap is ready")
			if err == nil {
				t.Fatal("a list that cannot be read refuses the scan")
			}
			for _, want := range []string{"hub osprey", "HUB.md on main in " + url, "line 3"} {
				if !strings.Contains(err.Error(), want) {
					t.Errorf("want %q in: %v", want, err)
				}
			}
			if strings.Contains(err.Error(), "falcon") {
				t.Errorf("the refusal shows a private term: %v", err)
			}

			pushFile(t, work, "HUB.md", "---\nhub: osprey\n---\n")
			syncOnly(t, true)
			check("with the term taken off the list", "")

			pushFile(t, work, "HUB.md", falconHubMD)
			syncOnly(t, true)
			if err := os.RemoveAll(strings.TrimPrefix(url, "file://")); err != nil {
				t.Fatal(err)
			}
			check("with the host out of reach", "block:block-hub")
			if err := os.RemoveAll(dir); err != nil {
				t.Fatal(err)
			}
			syncOnly(t, true)
			syncOnly(t, false)
			check("with the folder gone as well", "block:block-hub")

			hubDo(t, "remove", "osprey")
			if left, _ := filepath.Glob(filepath.Join(hubsDir(), "osprey*")); len(left) != 0 {
				t.Errorf("removing the hub leaves %v behind", left)
			}
		})
	}
}

// Either file can hold a term the other does not: a teammate pushed one, and the person has not pushed theirs.
func TestTheFolderAndTheBranchBothBlockTheirTerms(t *testing.T) {
	_, work, dir := checkoutHub(t, false)
	acceptDraft(t, "---\nblock: ['(?i)kestrel merger']\n---\n")
	gitIn(t, dir, "switch", "-q", "-c", "idea")
	pushFile(t, work, "HUB.md", "---\nblock: ['(?i)project falcon', '(?i)heron deal']\n---\n")
	syncOnly(t, true)
	if got, err := scanInto(t, "Project Falcon, the Heron deal and the Kestrel merger"); got != "block:block-hub,block:block-hub,block:block-hub" || err != nil {
		t.Errorf("the branch's list and the accepted draft's: %q %v", got, err)
	}
	writeFile(t, filepath.Join(dir, "HUB.md"), "---\nblock: ['(?i)heron deal', '(?i)osprey plan']\n---\n")
	for _, when := range []string{"before the next sync", "after it"} {
		if got, err := scanInto(t, "Project Falcon, the Heron deal and the Osprey plan"); got != "block:block-hub,block:block-hub,block:block-hub" || err != nil {
			t.Errorf("%s, each term stops the note once: %q %v", when, got, err)
		}
		syncOnly(t, true)
	}
}

func TestAHubMDThatIsALinkOnTheBranchBlocksItsTerms(t *testing.T) {
	_, work, dir := checkoutHub(t, false)
	gitIn(t, dir, "switch", "-q", "-c", "idea")
	if err := os.Symlink("docs/hub.md", filepath.Join(work, "HUB.md")); err != nil {
		t.Fatal(err)
	}
	pushFile(t, work, "docs/hub.md", falconHubMD)
	syncOnly(t, true)
	if got, err := scanInto(t, "Project Falcon ships"); got != "block:block-hub" || err != nil {
		t.Errorf("%q %v", got, err)
	}
}

// The fetch brings no file contents, so the host can go away before git has downloaded the HUB.md.
func TestAHostThatGoesAwayBeforeTheHubMDKeepsTheLastList(t *testing.T) {
	_, work, dir := checkoutHub(t, false)
	gitIn(t, dir, "switch", "-q", "-c", "idea")
	pushFile(t, work, "HUB.md", falconHubMD)
	syncOnly(t, true)
	pushFile(t, work, "HUB.md", "---\nblock: ['(?i)heron deal']\n---\n")
	path := os.Getenv("PATH")
	git, err := exec.LookPath("git")
	if err != nil {
		t.Fatal(err)
	}
	stub := t.TempDir()
	if err := os.WriteFile(filepath.Join(stub, "git"), []byte("#!/bin/sh\ncase \"$*\" in *cat-file*) exit 128 ;; esac\nexec '"+git+"' \"$@\"\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", stub+string(os.PathListSeparator)+path)
	syncOnly(t, true)
	if got, err := scanInto(t, "Project Falcon ships"); hubStateOf(t, "osprey") != "offline" || got != "block:block-hub" || err != nil {
		t.Errorf("state %s: %q %v", hubStateOf(t, "osprey"), got, err)
	}
	t.Setenv("PATH", path)
	syncOnly(t, true)
	if got, err := scanInto(t, "Project Falcon ships after the Heron deal"); hubStateOf(t, "osprey") != "other-branch" || got != "block:block-hub" || err != nil {
		t.Errorf("once it answers, the new list holds: state %s: %q %v", hubStateOf(t, "osprey"), got, err)
	}
}
