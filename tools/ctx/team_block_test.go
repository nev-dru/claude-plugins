package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const falconBlockYAML = "- '(?i)project falcon'\n"

// layoutHub is a git hub team in the older layout, whose block.yaml names terms that must not enter it. Its host leaves
// file contents out of a clone, as GitHub and GitLab do. It returns what checkoutHub does.
func layoutHub(t *testing.T, managed bool) (url, work, dir string) {
	t.Helper()
	syncHome(t)
	url, work = gitOrigin(t, map[string]string{"kinds.yaml": "{}\n", "entries/a.md": "# A\n", "plan.md": "# Plan\n"})
	gitIn(t, strings.TrimPrefix(url, "file://"), "config", "uploadpack.allowFilter", "true")
	if managed {
		hubDo(t, "add", url, "--name", "team")
		return url, work, filepath.Join(hubsDir(), "team")
	}
	dir = filepath.Join(t.TempDir(), "team")
	hubDo(t, "add", url, "--name", "team", "--path", dir)
	return url, work, dir
}

func TestTheBlockYAMLOnTheBranchHoldsWhenTheFolderCannotFollow(t *testing.T) {
	for _, c := range cannotFollow {
		t.Run(c.name, func(t *testing.T) {
			url, work, dir := layoutHub(t, c.managed)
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
			check("before anything blocks the term", "")
			pushFile(t, work, "block.yaml", falconBlockYAML)
			syncOnly(t, true)
			if got := hubStateOf(t, "team"); got != c.state || fileExists(filepath.Join(dir, "block.yaml")) {
				t.Fatalf("the sync must leave the folder alone, or this tests nothing: %s", got)
			}
			check("after the sync that fetches the file", "block:block-team-block-yaml")

			pushFile(t, work, "block.yaml", "terms: falcon\n")
			syncOnly(t, true)
			_, err := scanInto(t, "The roadmap is ready")
			if err == nil {
				t.Fatal("a list that cannot be read refuses the scan")
			}
			for _, want := range []string{"hub team", "block.yaml on main in " + url, "line 1"} {
				if !strings.Contains(err.Error(), want) {
					t.Errorf("want %q in: %v", want, err)
				}
			}

			pushFile(t, work, "block.yaml", "[]\n")
			syncOnly(t, true)
			check("with the term taken off the list", "")

			pushFile(t, work, "block.yaml", falconBlockYAML)
			syncOnly(t, true)
			if err := os.RemoveAll(strings.TrimPrefix(url, "file://")); err != nil {
				t.Fatal(err)
			}
			check("with the host out of reach", "block:block-team-block-yaml")
			if err := os.RemoveAll(dir); err != nil {
				t.Fatal(err)
			}
			syncOnly(t, true)
			check("with the folder gone as well", "block:block-team-block-yaml")

			hubDo(t, "remove", "team")
			if left, _ := filepath.Glob(filepath.Join(hubsDir(), "team*")); len(left) != 0 {
				t.Errorf("removing the hub leaves %v behind", left)
			}
		})
	}
}

func TestTheFolderAndTheBranchBothKeepTheirTermsOut(t *testing.T) {
	url, work, dir := layoutHub(t, true)
	pushFile(t, work, "block.yaml", "- '(?i)project falcon'\n- '(?i)heron deal'\n")
	writeFile(t, filepath.Join(dir, "block.yaml"), "- '(?i)heron deal'\n- '(?i)osprey plan'\n")
	syncOnly(t, true)
	const rule = "block:block-team-block-yaml"
	if got, err := scanInto(t, "Project Falcon, the Heron deal and the Osprey plan"); got != rule+","+rule+","+rule || err != nil {
		t.Errorf("each term stops the note once: %q %v", got, err)
	}
	writeFile(t, filepath.Join(dir, "block.yaml"), "terms: osprey\n")
	if _, err := scanInto(t, "The roadmap is ready"); err == nil || !strings.Contains(err.Error(), filepath.Join(dir, "block.yaml")) || strings.Contains(err.Error(), url) {
		t.Errorf("the refusal names the file in the folder, not the one on the branch: %v", err)
	}
}

// bin/ctx-promote fetches the hub's branch before it writes and before it pushes, and no sync runs in between.
func TestABlockYAMLFetchedSinceTheLastSyncHolds(t *testing.T) {
	url, work, dir := layoutHub(t, true)
	pushFile(t, work, "block.yaml", falconBlockYAML)
	gitIn(t, dir, "fetch", "-q", "origin", "main")
	if got, err := scanInto(t, "Project Falcon ships"); got != "block:block-team-block-yaml" || err != nil {
		t.Errorf("%q %v", got, err)
	}

	syncOnly(t, true)
	withChanges(t, dir)
	pushFile(t, work, "block.yaml", "[]\n")
	gitIn(t, dir, "fetch", "-q", "origin", "main")
	if err := os.Remove(filepath.Join(dir, "block.yaml")); err != nil {
		t.Fatal(err)
	}
	if err := os.RemoveAll(strings.TrimPrefix(url, "file://")); err != nil {
		t.Fatal(err)
	}
	if got, err := scanInto(t, "Project Falcon ships"); got != "block:block-team-block-yaml" || err != nil {
		t.Errorf("a file git can no longer download leaves the last list in force: %q %v", got, err)
	}
}
