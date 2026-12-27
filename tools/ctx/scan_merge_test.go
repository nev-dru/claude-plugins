package main

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// These tests come from a leak: a person merged the hub's branch in their own hub folder, typed a secret while they
// resolved the conflict, and the push sent it. What a merge commit itself adds is judged as in an ordinary commit;
// what it only brings together is not.

// mergeFx is a hub folder of the person's own, its bare host, and a teammate's clone.
type mergeFx struct {
	t          *testing.T
	mine, mate string
}

// What the two sides wrote in the same place. The rules of a team hub refuse both lines of the teammate, who pushed
// them before the merge. The person's part is the longer one, so a diff that shows moved text shows the teammate's.
const (
	matePath = "Run /home/sam/bin/token first.\n"
	mateTerm = "Project Nightjar needs a second token.\n"
	myLines  = "Take the token from the vault.\nIt lasts an hour.\nThen restart the service.\n"
)

func newMergeFx(t *testing.T, files map[string]string) mergeFx {
	t.Helper()
	url, mine := gitOrigin(t, files)
	mate := filepath.Join(t.TempDir(), "mate")
	gitIn(t, mine, "clone", "-q", url, mate)
	syncHome(t, &Hub{Name: "vault", Path: mine, Mode: "editable", Format: "plain", Visibility: "team", Branch: "main"})
	addToFile(t, hubsPath(), "\nblock:\n    - (?i)project nightjar\n")
	if _, err := syncHubs(syncOpts{}); err != nil {
		t.Fatal(err)
	}
	return mergeFx{t, mine, mate}
}

func (fx mergeFx) write(dir, path, text string) { writeFile(fx.t, filepath.Join(dir, path), text) }

func (fx mergeFx) commit(dir, msg string) {
	fx.t.Helper()
	gitIn(fx.t, dir, "add", "-A")
	gitIn(fx.t, dir, "commit", "-q", "-m", msg)
}

// conflict merges what the teammate pushed and leaves the conflict to resolve.
func (fx mergeFx) conflict() {
	fx.t.Helper()
	gitIn(fx.t, fx.mate, "push", "-q", "origin", "main")
	gitIn(fx.t, fx.mine, "fetch", "-q", "origin")
	merge := exec.Command("git", "-C", fx.mine, "merge", "-q", "origin/main")
	merge.Env = append(os.Environ(), gitIdentity...)
	if out, err := merge.CombinedOutput(); err == nil || !strings.Contains(string(out), "CONFLICT") {
		fx.t.Fatalf("the two sides conflict: %s", out)
	}
}

// push is the scan ctx-promote runs before it pushes the folder.
func (fx mergeFx) push() (exit int, out string) {
	fx.t.Helper()
	var b bytes.Buffer
	scanOut = &b
	defer func() { scanOut = os.Stdout }()
	exit, err := scanCommand([]string{"--hub", "vault", "--range", fx.mine}, "")
	if err != nil {
		fx.t.Fatal(err)
	}
	return exit, b.String()
}

// bothEdited is the usual conflict: the teammate's line and the person's stand in the same place of one note.
func bothEdited(t *testing.T) mergeFx {
	t.Helper()
	fx := newMergeFx(t, map[string]string{"notes/deploy.md": "Deploy payments.\n\nAsk for a token.\n", "notes/other.md": "Nothing here conflicts.\n"})
	fx.write(fx.mate, "notes/deploy.md", "Deploy payments.\n\n"+matePath+mateTerm)
	fx.commit(fx.mate, "name the script")
	fx.write(fx.mine, "notes/deploy.md", "Deploy payments.\n\n"+myLines)
	fx.commit(fx.mine, "name the vault")
	fx.conflict()
	return fx
}

func TestAPushStopsAtWhatAPersonTypedIntoAMerge(t *testing.T) {
	for _, c := range []struct{ name, file, typed, check string }{
		{"a secret", "notes/deploy.md", "export GITHUB_TOKEN=" + fakeGitHubToken(51), `"check":"secret"`},
		{"a hidden character", "notes/deploy.md", "Take the token\u200b from the vault.", `"rule":"zero-width"`},
		{"a blocked term", "notes/deploy.md", "Ask the Project Nightjar team.", `"check":"block"`},
		{"a path of one person's folder", "notes/deploy.md", "Run /home/dana/bin/token first.", `"check":"path"`},
		{"a secret in a file without a conflict", "notes/other.md", "export GITHUB_TOKEN=" + fakeGitHubToken(52), `"check":"secret"`},
		{"a secret in a new file that is no note", "scripts/token.sh", "export GITHUB_TOKEN=" + fakeGitHubToken(53), `"check":"secret"`},
	} {
		t.Run(c.name, func(t *testing.T) {
			fx := bothEdited(t)
			fx.write(fx.mine, "notes/deploy.md", "Deploy payments.\n\n"+matePath+mateTerm+myLines)
			if c.file == "scripts/token.sh" {
				fx.write(fx.mine, c.file, c.typed+"\n")
			} else {
				addToFile(t, filepath.Join(fx.mine, c.file), c.typed+"\n")
			}
			fx.commit(fx.mine, "merge")
			exit, out := fx.push()
			if exit != 1 || !strings.Contains(out, c.check) || !strings.Contains(out, "commit "+headOf(t, fx.mine)[:7]+" "+c.file) {
				t.Fatalf("exit %d\n%s", exit, out)
			}
			if strings.Count(out, `"check"`) != 1 {
				t.Errorf("only what the person typed is found: %s", out)
			}
		})
	}
}

// The teammate's lines are on the host already, wherever the person puts them.
func TestAPushTakesAMergeThatOnlyBringsLinesTogether(t *testing.T) {
	for name, resolved := range map[string]string{
		"the teammate's lines first":               matePath + mateTerm + myLines,
		"the person's lines first":                 myLines + matePath + mateTerm,
		"the teammate's lines alone":               matePath + mateTerm,
		"between the teammate's lines":             matePath + myLines + mateTerm,
		"with a harmless line of the merge itself": matePath + mateTerm + myLines + "Either way works.\n",
	} {
		t.Run(name, func(t *testing.T) {
			fx := bothEdited(t)
			fx.write(fx.mine, "notes/deploy.md", "Deploy payments.\n\n"+resolved)
			fx.commit(fx.mine, "merge")
			if exit, out := fx.push(); exit != 0 {
				t.Fatalf("exit %d\n%s", exit, out)
			}
		})
	}
}

// The person clears a false finding in the message of the merge commit, as in any other commit.
func TestAMergeCommitsMessageCarriesItsAllows(t *testing.T) {
	fx := bothEdited(t)
	token := fakeGitHubToken(54)
	fx.write(fx.mine, "notes/deploy.md", "An example: GITHUB_TOKEN="+token+"\n")
	fx.commit(fx.mine, "merge\n\nScan-Allowed: "+hitFingerprint("github-pat", token)+" — an invented token")
	if exit, out := fx.push(); exit != 0 {
		t.Fatalf("exit %d\n%s", exit, out)
	}
}

// git resolves no conflict in a merge of three branches, but a person can still edit it before the commit.
func TestAPushReadsAMergeOfThreeBranches(t *testing.T) {
	fx := newMergeFx(t, map[string]string{"a.md": "a\n", "b.md": "b\n"})
	for _, b := range []string{"b", "c"} {
		gitIn(t, fx.mine, "switch", "-q", "-c", b, "origin/main")
		fx.write(fx.mine, "notes/"+b+".md", "From branch "+b+".\n")
		fx.commit(fx.mine, b)
	}
	gitIn(t, fx.mine, "switch", "-q", "main")
	gitIn(t, fx.mine, "merge", "-q", "--no-ff", "-m", "merge both", "b", "c")
	if exit, out := fx.push(); exit != 0 {
		t.Fatalf("a clean merge is taken: exit %d\n%s", exit, out)
	}
	addToFile(t, filepath.Join(fx.mine, "a.md"), "export GITHUB_TOKEN="+fakeGitHubToken(55)+"\n")
	gitIn(t, fx.mine, "commit", "-q", "-a", "--amend", "--no-edit")
	if exit, out := fx.push(); exit != 1 || !strings.Contains(out, "commit "+headOf(t, fx.mine)[:7]+" a.md") {
		t.Fatalf("exit %d\n%s", exit, out)
	}
}

// Private text both sides already hold is not asked about again in the merge: what the person let in with a commit of
// their own, and what the teammate pushed, also when the teammate moved the note. Private text typed into the merge is.
func TestAMergeIsAskedOnlyAboutThePrivateTextItAdds(t *testing.T) {
	const (
		pushedTitle, pushedBody = "Locker keys hang behind the front desk", "Sign the sheet beside them, and put the key back on the same hook before six in the evening."
		typedTitle, typedBody   = "The roof door sticks when it rains", "Lift the handle while you push, and tell the caretaker when the lower hinge starts to creak again."
	)
	fx := newOrbitFx(t)
	addPersonalNote(t, fx.applyFx, "01M4B9ABCDEFGHJKMNPQRSTVW5", pushedTitle, pushedBody)
	addPersonalNote(t, fx.applyFx, "01M4B9ABCDEFGHJKMNPQRSTVW6", typedTitle, typedBody)
	fx.index()
	fx.write(PlanRow{Key: "3", Op: "new", Copies: []PlanCopy{orbitCopy("Retried pushes", strings.Repeat("The server keeps a list of the pushes it applied this week. ", 6))}})
	fx.lands("promote: 1 notes — Retried pushes")
	fx.pushed()
	file, _ := fx.note("retried-pushes")

	const moved = "decisions/2026-03-09-pushes.md"
	mate := filepath.Join(t.TempDir(), "mate")
	gitIn(t, fx.orbitDir, "clone", "-q", git(fx.orbitDir, "remote", "get-url", "origin"), mate)
	gitIn(t, mate, "mv", "decisions/"+filepath.Base(file), moved)
	addToFile(t, filepath.Join(mate, moved), "\n"+pushedTitle+". "+pushedBody+"\n")
	gitIn(t, mate, "commit", "-qam", "move the note")

	addToFile(t, file, "\n"+keptTitle+". "+keptBody+"\n")
	gitIn(t, fx.orbitDir, "commit", "-qam", "Name the permits", "-m", widenTrailer)
	if exit, out := fx.scanPush(); exit != 0 {
		t.Fatalf("the person's yes covers their own commit: %s", out)
	}

	m := mergeFx{t: t, mine: fx.orbitDir, mate: mate}
	m.conflict()
	b, err := os.ReadFile(filepath.Join(fx.orbitDir, moved))
	if err != nil {
		t.Fatal(err)
	}
	var both []string
	for _, l := range strings.Split(string(b), "\n") {
		if !strings.HasPrefix(l, "<<<<<<<") && l != "=======" && !strings.HasPrefix(l, ">>>>>>>") {
			both = append(both, l)
		}
	}
	resolved := strings.Join(both, "\n")
	m.write(m.mine, moved, resolved+"\nBoth lines stay.\n")
	m.commit(m.mine, "merge")
	if exit, out := fx.scanPush(); exit != 0 {
		t.Fatalf("text either side already held is not asked about again: %s", out)
	}

	m.write(m.mine, moved, resolved+"\n"+typedTitle+". "+typedBody+"\n")
	gitIn(t, m.mine, "commit", "-q", "-a", "--amend", "--no-edit")
	if exit, out := fx.scanPush(); exit != 1 || !strings.Contains(out, "private-origin") || !strings.Contains(out, moved) {
		t.Fatalf("private text typed into the merge stops the push: %d %s", exit, out)
	}
}
