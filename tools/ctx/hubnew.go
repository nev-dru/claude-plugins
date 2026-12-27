package main

import (
	"bufio"
	"embed"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"

	"github.com/mattn/go-isatty"
)

// newHubFiles are the files of a new hub, with an @NAME@ where a value goes (newHub.texts).
//
//go:embed all:newhub
var newHubFiles embed.FS

// newHubPaths are those files in the order ctx hub new lists them, each with what it is for.
var newHubPaths = []struct{ path, use string }{
	{"HUB.md", "what belongs here, where each kind of note goes, and how notes arrive"},
	{"README.md", "how a teammate joins"},
	{"check-notes.sh", "runs ctx scan on every commit of a change"},
	{".gitlab-ci.yml", "GitLab runs check-notes.sh"},
	{".github/workflows/check-notes.yml", "GitHub runs check-notes.sh"},
}

const hubNewUsage = "usage: ctx hub new <folder> [--address <git address>] [--publish push|request] [--name N]"

// hubAsk is where ctx hub new reads its answers, and hubAsks whether a person is there to give them. Tests set both.
var (
	hubAsk  io.Reader = os.Stdin
	hubAsks           = func() bool { return isatty.IsTerminal(os.Stdin.Fd()) }
)

// newHub is what ctx hub new writes and registers.
type newHub struct {
	Name    string
	Address string // as shownAddress gives it: it goes into files a team reads, so it never holds a sign-in
	Publish string // push | request
	Branch  string
	Folder  string
	Fresh   bool // the folder is no git repository yet, so ctx makes it one
	Linked  bool // the checkout's origin is Address already
	Pin     ctxPin
}

// hubNew is `ctx hub new <folder>`: it writes a hub a team can share into a folder of the person's own, commits it
// there and registers it. It contacts no host: the person makes the repository and pushes. It checks and asks
// everything before it writes anything.
func hubNew(args []string) error {
	fs := flag.NewFlagSet("hub new", flag.ContinueOnError)
	address := fs.String("address", "", "")
	publish := fs.String("publish", "", "")
	name := fs.String("name", "", "")
	flagArgs, pos := splitArgs(fs, args)
	if err := fs.Parse(flagArgs); err != nil {
		return err
	}
	if len(pos) != 1 || strings.HasPrefix(pos[0], "-") {
		return errors.New(hubNewUsage)
	}
	n := newHub{Name: *name, Address: *address, Publish: *publish}
	var err error
	if n.Pin, err = readPin(os.Getenv("CTX_PIN")); err != nil {
		return err
	}
	if n.Folder, err = filepath.Abs(expandHome(pos[0])); err != nil {
		return err
	}
	if err := n.readFolder(); err != nil {
		return err
	}
	if err := n.askMissing(); err != nil {
		return err
	}
	if n.Name == "" {
		n.Name = defaultHubName(n.Address) // the name a teammate's ctx hub add gives it
	}
	unlock, err := lockHubAdd()
	if err != nil {
		return err
	}
	defer unlock()
	hs, err := loadHubs()
	if err != nil {
		return err
	}
	h := &Hub{Name: n.Name, Git: n.Address, Path: n.Folder, Mode: "editable", Format: "hub"}
	if n.Branch != "main" {
		h.Branch = n.Branch
	}
	if err := validateHub(h); err != nil {
		return err
	}
	for _, o := range hs {
		switch {
		case o.Name == h.Name:
			return fmt.Errorf("a hub named %s exists (ctx hub list); give this one another name with --name", h.Name)
		case o.Git != "" && repoKey(o.Git) == repoKey(h.Git):
			return fmt.Errorf("hub %s already reads %s", o.Name, n.Address)
		case o.resolved().Root() == n.Folder:
			return fmt.Errorf("hub %s already reads %s", o.Name, n.Folder)
		}
	}
	undo, err := n.write()
	if err != nil {
		undo()
		return err
	}
	if err := saveHubs(append(slices.Clone(hs), h)); err != nil {
		undo()
		return err
	}
	if err := n.commit(); err != nil {
		undo()
		if e := saveHubs(hs); e != nil {
			return fmt.Errorf("%w\nand hub %s could not be taken off the list again: %v", err, h.Name, e)
		}
		return err
	}
	n.report()
	if _, err := syncHubs(syncOpts{Only: []string{h.Name}, Force: true, Wait: true, NoVectors: true}); err != nil {
		return fmt.Errorf("hub %s is registered but not indexed yet: %w", h.Name, err)
	}
	return nil
}

// readFolder refuses a folder ctx hub new would have to change more in than its own files, and takes the branch and
// the address of one that is a git checkout already, such as the clone of an empty project.
func (n *newHub) readFolder() error {
	if hasGlob(n.Folder) {
		return fmt.Errorf("%s: the path of a hub's folder cannot hold * ? [ or {", n.Folder)
	}
	if fileExists(n.Folder) {
		return fmt.Errorf("%s is a file; name a folder", n.Folder)
	}
	for _, f := range newHubPaths {
		if _, err := os.Lstat(filepath.Join(n.Folder, f.path)); err == nil {
			return fmt.Errorf("%s has a %s already, and ctx hub new overwrites nothing; move that file away first, or register the folder as it is with ctx hub add", n.Folder, f.path)
		}
	}
	if !isClone(n.Folder) {
		ents, err := os.ReadDir(n.Folder)
		if err != nil && !os.IsNotExist(err) {
			return err
		}
		for _, e := range ents {
			if e.Name() != ".DS_Store" { // macOS leaves one in a folder somebody looked at
				return fmt.Errorf("%s is not empty and is not a git repository; name a new or empty folder, or register the notes you have with ctx hub add %s", n.Folder, shellWord(n.Folder))
			}
		}
		n.Fresh, n.Branch = true, "main"
		return nil
	}
	branch, err := gitCmd(n.Folder, "symbolic-ref", "--quiet", "--short", "HEAD")
	if err != nil {
		return fmt.Errorf("%s is on no branch; switch to the branch the hub should live on first", n.Folder)
	}
	if !branchNameRe.MatchString(branch) {
		return fmt.Errorf("branch %q: ctx hub new needs a branch name of letters, digits and . _ / -", branch)
	}
	n.Branch = branch
	origin := git(n.Folder, "remote", "get-url", "origin")
	if origin == "" {
		return nil
	}
	if n.Address == "" {
		n.Address = origin
	} else if repoKey(n.Address) != repoKey(origin) {
		return fmt.Errorf("the origin of %s is %s, not %s; leave --address out to use it", n.Folder, shownAddress(origin), shownAddress(n.Address))
	}
	n.Linked = true
	return nil
}

var (
	branchNameRe = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._/-]*$`)
	// newAddressRe keeps out what would end a word in the shell, in YAML or in Markdown, where the address is written.
	newAddressRe = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9@:/._~+%,=-]*$`)
)

func checkNewAddress(addr string) (string, error) {
	addr = shownAddress(strings.TrimSpace(addr))
	_, path := splitGitAddress(addr)
	if !isGitURL(addr) || !newAddressRe.MatchString(addr) || strings.Trim(path, "/") == "" {
		return "", fmt.Errorf("%q is not a git address a teammate can join, such as git@gitlab.com:acme/payments-context.git", addr)
	}
	return addr, nil
}

func checkPublish(v string) (string, error) {
	if v = strings.ToLower(strings.TrimSpace(v)); v != "push" && v != "request" {
		return "", fmt.Errorf("%q: answer push or request", v)
	}
	return v, nil
}

// askMissing asks for what no flag said. Without a person at a terminal it names the flags instead.
func (n *newHub) askMissing() error {
	questions := []struct {
		flag  string
		value *string
		check func(string) (string, error)
		ask   string
	}{
		{"--address <git address>", &n.Address, checkNewAddress, `Which git address will your team join it at? The repository may not exist yet.
Such as git@gitlab.com:acme/payments-context.git: `},
		{"--publish push|request", &n.Publish, checkPublish, `Does the hub take direct pushes or requests?
  push     a confirmed note goes straight to ` + n.Branch + `
  request  a confirmed note waits in a merge or pull request for a review
push or request: `},
	}
	var missing []string
	for _, q := range questions {
		if *q.value == "" {
			missing = append(missing, q.flag)
			continue
		}
		v, err := q.check(*q.value)
		if err != nil {
			return err
		}
		*q.value = v
	}
	if len(missing) == 0 {
		return nil
	}
	unanswered := fmt.Errorf("ctx hub new needs an answer: add %s", strings.Join(missing, " and "))
	if !hubAsks() {
		return unanswered
	}
	in := bufio.NewReader(hubAsk)
	for _, q := range questions {
		for *q.value == "" {
			fmt.Fprint(hubOut, q.ask)
			line, readErr := in.ReadString('\n')
			v, err := q.check(line)
			switch {
			case err == nil:
				*q.value = v
			case readErr != nil:
				fmt.Fprintln(hubOut)
				return unanswered
			default:
				fmt.Fprintln(hubOut, err)
			}
		}
	}
	return nil
}

// join is the line a teammate runs.
func (n *newHub) join() string {
	line := "ctx hub add " + n.Address + " --editable"
	if n.Branch != "main" {
		line += " --branch " + n.Branch
	}
	return line
}

// texts gives each file of the new hub its text.
func (n *newHub) texts() (map[string]string, error) {
	fill := strings.NewReplacer("@HUB@", n.Name, "@PUBLISH@", n.Publish, "@BRANCH@", n.Branch, "@JOIN@", n.join(),
		"@TAG@", n.Pin.Tag, "@CHECKSUMS@", strings.Join(n.Pin.Checksums, "\n"))
	out := map[string]string{}
	for _, f := range newHubPaths {
		b, err := newHubFiles.ReadFile("newhub/" + f.path)
		if err != nil {
			return nil, err
		}
		out[f.path] = fill.Replace(string(b))
	}
	return out, nil
}

// write puts the files into the folder and stages them, in a new repository when the folder is none yet. undo takes
// back exactly what write made, whether or not it got to the end.
func (n *newHub) write() (undo func(), err error) {
	var made []string // in the order they were made
	repo := false
	undo = func() {
		if repo {
			os.RemoveAll(filepath.Join(n.Folder, ".git"))
		} else if !n.Fresh {
			gitCmd(n.Folder, append([]string{"reset", "--quiet", "--"}, n.paths()...)...)
		}
		for _, p := range slices.Backward(made) {
			os.Remove(p) // a folder that holds something else by now stays
		}
	}
	texts, err := n.texts()
	if err != nil {
		return undo, err
	}
	mkdir := func(dir string) error {
		var missing []string
		for d := dir; !dirExists(d); d = filepath.Dir(d) {
			missing = append(missing, d)
		}
		for _, d := range slices.Backward(missing) {
			if err := os.Mkdir(d, 0o755); err != nil {
				return err
			}
			made = append(made, d)
		}
		return nil
	}
	for _, f := range newHubPaths {
		p := filepath.Join(n.Folder, f.path)
		if err := mkdir(filepath.Dir(p)); err != nil {
			return undo, err
		}
		out, err := os.OpenFile(p, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o644)
		if err != nil {
			return undo, err
		}
		made = append(made, p)
		_, err = out.WriteString(texts[f.path])
		if err := errors.Join(err, out.Close()); err != nil {
			return undo, err
		}
	}
	if n.Fresh {
		repo = true
		if out, err := gitCmd(n.Folder, "init", "--quiet"); err != nil {
			return undo, fmt.Errorf("git init: %s", out)
		}
		// Not init's own --initial-branch, which needs git 2.28.
		if out, err := gitCmd(n.Folder, "symbolic-ref", "HEAD", "refs/heads/"+n.Branch); err != nil {
			return undo, fmt.Errorf("git symbolic-ref: %s", out)
		}
	}
	if out, err := gitCmd(n.Folder, append([]string{"add", "--force", "--"}, n.paths()...)...); err != nil {
		return undo, fmt.Errorf("git add: %s", out)
	}
	return undo, nil
}

func (n *newHub) paths() []string {
	var out []string
	for _, f := range newHubPaths {
		out = append(out, f.path)
	}
	return out
}

// commit commits ctx's own files and leaves out whatever else the person has staged.
func (n *newHub) commit() error {
	args := append([]string{"commit", "--quiet", "--message", "hub: start " + n.Name, "--"}, n.paths()...)
	if out, err := gitCmd(n.Folder, args...); err != nil {
		return fmt.Errorf("git could not commit the new hub, so nothing was kept: %s", out)
	}
	return nil
}

func (n *newHub) report() {
	fmt.Fprintf(hubOut, "wrote hub %s into %s and committed it on %s:\n", n.Name, n.Folder, n.Branch)
	for _, f := range newHubPaths {
		fmt.Fprintf(hubOut, "  %-34s %s\n", f.path, f.use)
	}
	fmt.Fprintf(hubOut, "It is registered on this computer as an editable hub that asks before it shares a note (publish: %s).\n", n.Publish)
	fmt.Fprint(hubOut, "Nothing was created on a host and nothing was pushed.\n\n")
	fmt.Fprint(hubOut, "1. Fill in \"What belongs here\" in HUB.md and commit it.\n")
	if n.Linked {
		fmt.Fprintf(hubOut, "2. Push it to %s:\n", n.Address)
	} else {
		fmt.Fprintf(hubOut, "2. Make an empty repository for %s on its host, then push:\n", n.Address)
		fmt.Fprintf(hubOut, "     git -C %s remote add origin %s\n", shellWord(n.Folder), n.Address)
	}
	fmt.Fprintf(hubOut, "     %s\n", firstPush(Hub{Path: n.Folder, Branch: n.Branch}))
	if n.Publish == "request" {
		fmt.Fprintf(hubOut, "   Then protect %s on the host: publish: request holds only people who write through ctx.\n", n.Branch)
	}
	fmt.Fprintf(hubOut, "3. Send your team the line that joins it:\n     %s\n", n.join())
}

// firstPush is the command that shares a hub's folder for the first time. ctx only prints it.
func firstPush(h Hub) string {
	return "git -C " + shellWord(h.Root()) + " push -u origin " + h.Branch
}

var shellSafeRe = regexp.MustCompile(`^[A-Za-z0-9@%+=:,./_-]+$`)

// shellWord is s as one word of a shell command the person pastes.
func shellWord(s string) string {
	if shellSafeRe.MatchString(s) {
		return s
	}
	return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'"
}

// ctxPin is the ctx build a plugin carries: its release tag and one "sha256  file" line per platform.
type ctxPin struct {
	Tag       string
	Checksums []string
}

var (
	pinTagRe = regexp.MustCompile(`^ctx-[0-9a-f]{12}$`)
	pinSumRe = regexp.MustCompile(`^[0-9a-f]{64}  ctx-[a-z0-9]+-[a-z0-9]+$`)
)

// readPin reads the plugin's ctx.pin, which the plugin's bin/ctx names in CTX_PIN. The build cannot know its own
// release: the tag is a hash of this source, and the checksums are of the finished files.
func readPin(path string) (ctxPin, error) {
	if path == "" {
		return ctxPin{}, errors.New("ctx hub new writes a check that downloads this ctx build, and only the ctx plugin knows which release that is: run it through the plugin's own ctx")
	}
	b, err := os.ReadFile(path)
	if err != nil {
		return ctxPin{}, err
	}
	lines := strings.Split(strings.TrimSpace(string(b)), "\n")
	p := ctxPin{Tag: lines[0], Checksums: lines[1:]}
	if !pinTagRe.MatchString(p.Tag) || len(p.Checksums) == 0 || slices.ContainsFunc(p.Checksums, func(l string) bool { return !pinSumRe.MatchString(l) }) {
		return ctxPin{}, fmt.Errorf("%s does not name a ctx release and its checksums", path)
	}
	return p, nil
}
