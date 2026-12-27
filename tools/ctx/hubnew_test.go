package main

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"gopkg.in/yaml.v3"
)

// These tests come from the goal of ctx hub new: a person starts a hub their team shares with one command, and a
// teammate joins it from one line. tests/test_hub_new.sh of the plugin takes two people through it.

const paymentsAddress = "git@gitlab.example.com:acme/payments-context.git"

// newHubHome gives the test a home with an empty hub list, a git identity and the plugin's own pin, and no terminal.
func newHubHome(t *testing.T) (folder string) {
	t.Helper()
	home := syncHome(t)
	pin, err := filepath.Abs("../../ctx/bin/ctx.pin")
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("CTX_PIN", pin)
	for _, kv := range gitIdentity {
		k, v, _ := strings.Cut(kv, "=")
		t.Setenv(k, v)
	}
	answer(t, false, "")
	return filepath.Join(home, "work", "payments context")
}

// answer puts lines where ctx hub new reads its answers; atTerminal says whether it may ask at all.
func answer(t *testing.T, atTerminal bool, lines string) {
	t.Helper()
	ask, asks := hubAsk, hubAsks
	hubAsk, hubAsks = strings.NewReader(lines), func() bool { return atTerminal }
	t.Cleanup(func() { hubAsk, hubAsks = ask, asks })
}

// tree is every file and folder under dir with the text of the files; .git is only named.
func tree(t *testing.T, dir string) string {
	t.Helper()
	var out strings.Builder
	filepath.WalkDir(dir, func(p string, d os.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		b, _ := os.ReadFile(p)
		out.WriteString(strings.TrimPrefix(p, dir) + "\n" + string(b))
		if d.Name() == ".git" {
			return filepath.SkipDir
		}
		return nil
	})
	return out.String()
}

func TestHubNewWritesAHubATeamCanShare(t *testing.T) {
	for _, publish := range []string{"push", "request"} {
		t.Run(publish, func(t *testing.T) {
			folder := newHubHome(t)
			out := captureHubOut(t)
			if err := hubCommand([]string{"new", folder, "--address", paymentsAddress, "--publish", publish}); err != nil {
				t.Fatal(err)
			}

			if got := git(folder, "ls-tree", "-r", "--name-only", "HEAD"); got != ".github/workflows/check-notes.yml\n.gitlab-ci.yml\nHUB.md\nREADME.md\ncheck-notes.sh" {
				t.Errorf("committed:\n%s", got)
			}
			if left, _ := gitCmd(folder, "status", "--porcelain"); left != "" {
				t.Errorf("left uncommitted: %s", left)
			}
			if remotes, _ := gitCmd(folder, "remote"); remotes != "" {
				t.Errorf("the person adds the remote, not ctx: %s", remotes)
			}

			hs, err := loadHubs()
			if err != nil || len(hs) != 1 {
				t.Fatalf("one hub is registered: %v %v", hs, err)
			}
			h := hs[0].resolved()
			if h.Name != "payments-context" || h.Git != paymentsAddress || h.Path != folder || h.Mode != "editable" || h.Visibility != "team" || h.Confirm != "before-sharing" {
				t.Errorf("registered as %+v", h)
			}
			if rule, err := publishRule(h); rule != publish || err != nil {
				t.Errorf("ctx reads publish %q from the HUB.md, want %q: %v", rule, publish, err)
			}
			b, _ := os.ReadFile(filepath.Join(folder, "HUB.md"))
			spec, err := parseHubSpec(string(b))
			if err != nil {
				t.Fatalf("HUB.md does not parse: %v", err)
			}
			if len(spec.Append) > 0 || len(spec.Notes) == 0 || spec.belongs() == "" {
				t.Errorf("a hub of one file per note, with a section on what belongs: %+v", spec)
			}
			for kind, p := range spec.Notes {
				if !strings.Contains(p.File, "{slug}") {
					t.Errorf("kind %s puts every note into %s", kind, p.File)
				}
			}

			readme, _ := os.ReadFile(filepath.Join(folder, "README.md"))
			join := strings.Index(string(readme), "ctx hub add "+paymentsAddress+" --editable\n")
			install := strings.Index(string(readme), "/plugin install ctx@nev-dru\n")
			if join < 0 || install < join || strings.Count(string(readme)[:install], "\n") > 15 {
				t.Errorf("the README opens with the line that joins the hub, then the plugin's install:\n%s", readme)
			}
			for _, want := range []string{
				"git -C '" + folder + "' remote add origin " + paymentsAddress + "\n",
				"git -C '" + folder + "' push -u origin main\n",
				"ctx hub add " + paymentsAddress + " --editable\n",
			} {
				if !strings.Contains(out.String(), want) {
					t.Errorf("not printed: %s in\n%s", want, out)
				}
			}
			if exit, found := hostScan(t, folder, ""); exit != 0 {
				t.Errorf("a new hub fails its own check:\n%s", found)
			}
		})
	}
}

func TestHubNewAsksForWhatNoFlagSaid(t *testing.T) {
	folder := newHubHome(t)
	if err := hubCommand([]string{"new", folder, "--publish", "push"}); err == nil || !strings.Contains(err.Error(), "--address") || strings.Contains(err.Error(), "--publish") {
		t.Fatalf("without a person to ask, it names the flag that is missing: %v", err)
	}
	if dirExists(filepath.Dir(folder)) {
		t.Fatal("a command that needs an answer wrote something")
	}

	out := captureHubOut(t)
	answer(t, true, "payments\n"+paymentsAddress+"\nyes\n\nRequest\n")
	if err := hubCommand([]string{"new", folder}); err != nil {
		t.Fatal(err)
	}
	if n := strings.Count(out.String(), "push or request: "); n != 3 {
		t.Errorf("asked %d times how notes arrive; two answers were neither push nor request:\n%s", n, out)
	}
	hs, _ := loadHubs()
	if h := findHub(hs, "payments-context"); h == nil || h.Git != paymentsAddress {
		t.Fatalf("the second address is the one it can use: %+v", h)
	} else if rule, err := publishRule(h.resolved()); rule != "request" || err != nil {
		t.Fatalf("publish %q %v", rule, err)
	}
}

// A person who made the project on the host first runs ctx hub new in its clone.
func TestHubNewTakesTheCloneOfAnEmptyProject(t *testing.T) {
	folder := newHubHome(t)
	os.MkdirAll(folder, 0o755)
	gitIn(t, folder, "init", "-q")
	gitIn(t, folder, "symbolic-ref", "HEAD", "refs/heads/trunk")
	gitIn(t, folder, "remote", "add", "origin", "https://sam:glpat-not-a-real-one@gitlab.example.com/acme/payments-context.git")
	out := captureHubOut(t)
	if err := hubCommand([]string{"new", folder, "--publish", "push"}); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(out.String(), "remote add") || !strings.Contains(out.String(), "push -u origin trunk\n") {
		t.Errorf("only the push is left to do:\n%s", out)
	}
	if want := "ctx hub add https://gitlab.example.com/acme/payments-context.git --editable --branch trunk\n"; !strings.Contains(out.String(), want) {
		t.Errorf("not printed: %s in\n%s", want, out)
	}
	var gitlab map[string]struct {
		Rules []struct {
			If string `yaml:"if"`
		} `yaml:"rules"`
	}
	b, _ := os.ReadFile(filepath.Join(folder, ".gitlab-ci.yml"))
	if err := yaml.Unmarshal(b, &gitlab); err != nil || len(gitlab["check-notes"].Rules) != 2 || !strings.HasSuffix(gitlab["check-notes"].Rules[1].If, `== "trunk"`) {
		t.Errorf("GitLab checks a push to trunk: %+v %v", gitlab, err)
	}
	var github struct {
		On struct {
			Push struct{ Branches []string }
		}
	}
	b, _ = os.ReadFile(filepath.Join(folder, ".github", "workflows", "check-notes.yml"))
	if err := yaml.Unmarshal(b, &github); err != nil || !slices.Equal(github.On.Push.Branches, []string{"trunk"}) {
		t.Errorf("GitHub checks a push to trunk: %+v %v", github, err)
	}
	registry, _ := os.ReadFile(hubsPath())
	if strings.Contains(out.String()+tree(t, folder)+string(registry), "glpat") {
		t.Error("the sign-in in the clone's address was written or printed")
	}
	hs, _ := loadHubs()
	if len(hs) != 1 || hs[0].resolved().Branch != "trunk" {
		t.Errorf("registered on the clone's branch: %+v", hs)
	}
}

func TestHubNewChangesNothingItRefuses(t *testing.T) {
	flags := []string{"--address", paymentsAddress, "--publish", "push"}
	clone := func(t *testing.T, folder string) {
		os.MkdirAll(folder, 0o755)
		gitIn(t, folder, "init", "-q")
	}
	for _, c := range []struct {
		name  string
		setup func(t *testing.T, folder string)
		args  []string
		want  string
	}{
		{"a folder of notes", func(t *testing.T, f string) { writeFile(t, filepath.Join(f, "retry.md"), "Retry twice.\n") }, flags, "not empty"},
		{"a checkout with a README", func(t *testing.T, f string) { clone(t, f); writeFile(t, filepath.Join(f, "README.md"), "# Ours\n") }, flags, "README.md already"},
		{"a checkout on no branch", func(t *testing.T, f string) {
			clone(t, f)
			gitIn(t, f, "commit", "-q", "--allow-empty", "-m", "start")
			gitIn(t, f, "checkout", "-q", "--detach")
		}, flags, "on no branch"},
		{"another repository's checkout", func(t *testing.T, f string) {
			clone(t, f)
			gitIn(t, f, "remote", "add", "origin", "git@gitlab.example.com:acme/other.git")
		}, flags, "not " + paymentsAddress},
		{"a hub of that name", func(t *testing.T, f string) {
			saveHubs([]*Hub{{Name: "payments-context", Path: t.TempDir()}})
		}, flags, "--name"},
		{"a repository that is a hub already", func(t *testing.T, f string) {
			saveHubs([]*Hub{{Name: "payments", Git: "https://gitlab.example.com/acme/payments-context"}})
		}, flags, "hub payments already reads"},
		{"an address only this computer knows", nil, []string{"--address", "../payments-context.git", "--publish", "push"}, "not a git address"},
		{"an address that runs a command", nil, []string{"--address", "https://gitlab.example.com/acme/$(id).git", "--publish", "push"}, "not a git address"},
		{"a third way to publish", nil, []string{"--address", paymentsAddress, "--publish", "review"}, "push or request"},
	} {
		t.Run(c.name, func(t *testing.T) {
			folder := newHubHome(t)
			if c.setup != nil {
				c.setup(t, folder)
			}
			files := tree(t, folder)
			registry, _ := os.ReadFile(hubsPath())
			err := hubCommand(append([]string{"new", folder}, c.args...))
			if err == nil || !strings.Contains(err.Error(), c.want) {
				t.Errorf("want a refusal that says %q, got %v", c.want, err)
			}
			if now := tree(t, folder); now != files {
				t.Errorf("the folder changed from\n%s\nto\n%s", files, now)
			}
			if now, _ := os.ReadFile(hubsPath()); !slices.Equal(now, registry) {
				t.Errorf("the hub list changed:\n%s", now)
			}
		})
	}
}

// The check has to name a release that exists, and only the plugin that runs ctx knows it.
func TestHubNewNeedsThePluginsPin(t *testing.T) {
	folder := newHubHome(t)
	for name, pin := range map[string]string{"run without the plugin": "", "another file": "hubnew.go"} {
		t.Setenv("CTX_PIN", pin)
		if err := hubCommand([]string{"new", folder, "--address", paymentsAddress, "--publish", "push"}); err == nil {
			t.Errorf("%s: a hub was written with no release to check it with", name)
		}
	}
	if dirExists(folder) {
		t.Error("the folder was made")
	}
}

func TestHubNewTakesEverythingBackWhenGitRefusesTheCommit(t *testing.T) {
	refuse := func(t *testing.T) {
		hooks := t.TempDir()
		writeFile(t, filepath.Join(hooks, "pre-commit"), "#!/bin/sh\necho 'no commits today' >&2\nexit 1\n")
		os.Chmod(filepath.Join(hooks, "pre-commit"), 0o755)
		writeFile(t, filepath.Join(os.Getenv("HOME"), ".gitconfig"), "[core]\n\thooksPath = "+hooks+"\n")
	}
	run := func(t *testing.T, folder string) {
		t.Helper()
		err := hubCommand([]string{"new", folder, "--address", paymentsAddress, "--publish", "push"})
		if err == nil || !strings.Contains(err.Error(), "no commits today") {
			t.Fatalf("git's own words are passed on: %v", err)
		}
		if hs, err := loadHubs(); len(hs) != 0 || err != nil {
			t.Fatalf("a hub that was not written is registered: %+v %v", hs, err)
		}
	}
	t.Run("in a new folder", func(t *testing.T) {
		folder := newHubHome(t)
		refuse(t)
		run(t, folder)
		if dirExists(filepath.Dir(folder)) {
			t.Fatalf("left behind:\n%s", tree(t, filepath.Dir(folder)))
		}
	})
	t.Run("in a checkout with work in it", func(t *testing.T) {
		folder := newHubHome(t)
		os.MkdirAll(folder, 0o755)
		gitIn(t, folder, "init", "-q")
		writeFile(t, filepath.Join(folder, "plan.md"), "staged, not committed\n")
		gitIn(t, folder, "add", "plan.md")
		files := tree(t, folder)
		refuse(t)
		run(t, folder)
		if now := tree(t, folder); now != files {
			t.Errorf("the checkout changed:\n%s", now)
		}
		if staged := git(folder, "diff", "--cached", "--name-only"); staged != "plan.md" {
			t.Errorf("staged: %q, want the person's own plan.md", staged)
		}
	})
}

// Until its first push a new hub is only in its folder. ctx says so, and names the push it leaves to the person.
func TestANewHubWaitsForItsFirstPush(t *testing.T) {
	folder := newHubHome(t)
	bare := filepath.Join(t.TempDir(), "payments-context.git")
	os.MkdirAll(bare, 0o755)
	gitIn(t, bare, "init", "-q", "--bare")
	if err := hubCommand([]string{"new", folder, "--address", "file://" + bare, "--publish", "push"}); err != nil {
		t.Fatal(err)
	}
	h := func() Hub { return resolvedHubs()[0] }
	waits := waitingCommits(h())
	if len(waits) != 1 || !strings.HasSuffix(waits[0].Clears, "git -C '"+folder+"' push -u origin main") {
		t.Fatalf("the hub's first commit waits for its push: %+v", waits)
	}
	if state := fetchHub(h()); state != "no-origin" {
		t.Errorf("state %q before the folder has a remote", state)
	}
	gitIn(t, folder, "remote", "add", "origin", "file://"+bare)
	gitIn(t, folder, "push", "-q", "-u", "origin", "main")
	if waits := waitingCommits(h()); len(waits) != 0 {
		t.Errorf("still listed after the push: %+v", waits)
	}
	if state := fetchHub(h()); state != "ok" {
		t.Errorf("state %q after the push", state)
	}
}
