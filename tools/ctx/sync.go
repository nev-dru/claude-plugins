package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

// verify opens and closes the index in dir, refusing one whose sha256 differs from its manifest.
func verify(dir string) (*Manifest, error) {
	db, m, err := openVerified(filepath.Join(dir, "index.db"), filepath.Join(dir, "manifest.json"))
	if err != nil {
		return nil, err
	}
	db.Close()
	return m, nil
}

// repoName is the basename of the git top level (or the working directory outside git); views are keyed by it.
func repoName() string {
	out, err := exec.Command("git", "rev-parse", "--show-toplevel").Output()
	if err != nil {
		wd, _ := os.Getwd()
		return filepath.Base(wd)
	}
	return filepath.Base(strings.TrimSpace(string(out)))
}

func copyIndexFiles(src, dst string) error {
	for _, f := range []string{"index.db", "manifest.json"} {
		b, err := os.ReadFile(filepath.Join(src, f))
		if err != nil {
			return err
		}
		if err := os.WriteFile(filepath.Join(dst, f), b, 0o644); err != nil {
			return err
		}
	}
	return nil
}

// newStage makes a private staging directory beside dir, so concurrent syncs never share one.
func newStage(dir string) (string, error) {
	if err := os.MkdirAll(filepath.Dir(dir), 0o755); err != nil {
		return "", err
	}
	return os.MkdirTemp(filepath.Dir(dir), filepath.Base(dir)+".staging-")
}

// swapIn replaces dir with the verified stage using directory renames: readers see the old index or the
// new one, never a mix (a reader that lands in the instant between the two renames retries). When two
// syncs race, the last one wins and both leave a valid index.
func swapIn(stage, dir string) error {
	for attempt := 0; attempt < 20; attempt++ {
		old := fmt.Sprintf("%s.old-%d-%d", dir, os.Getpid(), attempt)
		if err := os.Rename(dir, old); err != nil && !os.IsNotExist(err) {
			time.Sleep(5 * time.Millisecond)
			continue
		}
		err := os.Rename(stage, dir)
		if err == nil {
			os.RemoveAll(old)
			return nil
		}
		if _, statErr := os.Stat(stage); statErr != nil {
			// The stage itself is unusable (not a race): put the previous index back and stop.
			if _, e := os.Stat(dir); os.IsNotExist(e) {
				os.Rename(old, dir)
			} else {
				os.RemoveAll(old)
			}
			return fmt.Errorf("could not swap in the new index at %s: %w", dir, err)
		}
		os.RemoveAll(old) // another sync put its index in place first; move it aside and try again
		time.Sleep(time.Duration(attempt+1) * time.Millisecond)
	}
	os.RemoveAll(stage)
	return fmt.Errorf("could not swap in the new index at %s", dir)
}

// installVerified verifies the index in tmp and only then swaps it in, so a bad download never replaces a good index.
func installVerified(tmp, dir string) (*Manifest, error) {
	m, err := verify(tmp)
	if err != nil {
		return nil, err
	}
	return m, swapIn(tmp, dir)
}

// installFrom copies a local build (e.g. the hub checkout's build/) into a private stage, verifies it and swaps it in.
func installFrom(src, dir string) (*Manifest, error) {
	stage, err := newStage(dir)
	if err != nil {
		return nil, err
	}
	if err := copyIndexFiles(src, stage); err != nil {
		os.RemoveAll(stage)
		return nil, err
	}
	m, err := installVerified(stage, dir)
	if err != nil {
		os.RemoveAll(stage)
	}
	return m, err
}

var gitTimeout = 2 * time.Minute

// gitCmd runs git without prompts (no terminal, ssh in batch mode) and with a timeout; it returns combined output.
func gitCmd(dir string, args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), gitTimeout)
	defer cancel()
	out, err := gitProcess(ctx, dir, args...).CombinedOutput()
	return strings.TrimSpace(string(out)), err
}

// gitProcess is a git command that never prompts, to be run by the caller.
func gitProcess(ctx context.Context, dir string, args ...string) *exec.Cmd {
	if dir != "" {
		args = append([]string{"-C", dir}, args...)
	}
	cmd := exec.CommandContext(ctx, "git", args...)
	cmd.Env = append(os.Environ(), "GIT_TERMINAL_PROMPT=0")
	if os.Getenv("GIT_SSH_COMMAND") == "" {
		cmd.Env = append(cmd.Env, "GIT_SSH_COMMAND=ssh -o BatchMode=yes")
	}
	return cmd
}

// A host that hides a repository from someone it does not let in answers "not found": git prints
// "repository '<address>' not found", and GitLab adds that the project could not be found or the person has no
// permission to view it.
var authFailRe = regexp.MustCompile(`(?i)authentication failed|permission denied|could not read (username|password)|repository not found|repository '[^']*' not found|could not be found or you don't have permission|access denied|returned error: 403`)
var hostKeyRe = regexp.MustCompile(`(?i)host key verification failed`)
var noBranchRe = regexp.MustCompile(`(?i)remote branch \S+ not found in upstream|couldn't find remote ref`)

// gitFailure names why a clone or fetch failed: auth (a credential or access problem), host-key (ssh did not
// accept the host's key), no-branch (the repository lacks the branch) or offline (anything else).
func gitFailure(out string) string {
	switch {
	case hostKeyRe.MatchString(out):
		return "host-key"
	case noBranchRe.MatchString(out):
		return "no-branch"
	case authFailRe.MatchString(out):
		return "auth"
	}
	return "offline"
}

func isClone(dir string) bool {
	return dirExists(filepath.Join(dir, ".git")) || fileExists(filepath.Join(dir, ".git"))
}

// clonePrefix starts the name of a folder beside a hub's that holds its clone in the making.
func clonePrefix(dir string) string { return "." + filepath.Base(dir) + ".clone-" }

// sweepCutOffClones removes what a clone that was cut off left beside the hub's folder. It runs at every fetch,
// because a hub that joined at the next try is never cloned again. A git that outlived its ctx may still write
// there, so only a folder untouched for an hour goes.
func sweepCutOffClones(dir string) {
	parent, prefix := filepath.Dir(dir), clonePrefix(dir)
	ents, _ := os.ReadDir(parent)
	for _, e := range ents {
		if info, err := e.Info(); err == nil && strings.HasPrefix(e.Name(), prefix) && time.Since(info.ModTime()) > time.Hour {
			os.RemoveAll(filepath.Join(parent, e.Name()))
		}
	}
}

// cloneHub clones beside the target and renames the clone once git has finished. A caller with a time limit can
// end ctx in the middle of a clone; cloned in place, the half-written folder would read as a finished clone to
// every later run.
func cloneHub(h Hub, dir string) string {
	parent, prefix := filepath.Dir(dir), clonePrefix(dir)
	os.MkdirAll(parent, 0o755)
	tmp, err := os.MkdirTemp(parent, prefix)
	if err != nil {
		return "offline"
	}
	defer os.RemoveAll(tmp)
	if out, err := gitCmd("", "clone", "--quiet", "--filter=blob:none", "--branch", h.Branch, h.Git, tmp); err != nil {
		return gitFailure(out)
	}
	// The rename replaces an empty folder at the target. It fails when another run finished the same clone
	// first, and then that clone serves.
	if err := os.Rename(tmp, dir); err != nil && !isClone(dir) {
		return "offline"
	}
	return "ok"
}

// fetchHub brings a git hub up to date: clone it when missing, else fetch and fast-forward a clean tree. It
// returns the hub's state and never merges, rebases or stashes, and never moves a branch other than h.Branch.
func fetchHub(h Hub) string {
	dir := h.Root()
	sweepCutOffClones(dir)
	if !isClone(dir) {
		if ents, _ := os.ReadDir(dir); len(ents) > 0 {
			return "not-a-clone"
		}
		return cloneHub(h, dir)
	}
	if out, err := gitCmd(dir, "fetch", "--quiet", "origin", h.Branch); err != nil {
		if git(dir, "remote", "get-url", "origin") == "" {
			return "no-origin" // a hub ctx hub new made, before its first push
		}
		return gitFailure(out)
	}
	if cur, err := gitCmd(dir, "symbolic-ref", "--quiet", "--short", "HEAD"); err != nil || cur != h.Branch {
		return "other-branch" // the user's checkout is on another branch (or detached): never move it
	}
	if out, _ := gitCmd(dir, "status", "--porcelain"); out != "" {
		return "dirty"
	}
	if _, err := gitCmd(dir, "merge", "--ff-only", "--quiet", "origin/"+h.Branch); err != nil {
		return "diverged"
	}
	return "ok"
}

// hostAnswered says that a fetch with this outcome brought the hub's branch, also when the hub's folder was left as it is.
func hostAnswered(state string) bool {
	return slices.Contains([]string{"ok", "other-branch", "dirty", "diverged"}, state)
}

// fingerprint changes whenever what a hub's reader reads may have changed: the clone's HEAD, where a shallow
// clone's history is cut off, the format and excludes, the HUB.md, and the path, size and modification time of
// every .md and .yaml file under its roots.
func fingerprint(h Hub, roots []string) string {
	sum := sha256.New()
	if hasHistory(h) { // a commit names a note's author and date without touching its file
		if out, err := gitCmd(h.Root(), "rev-parse", "HEAD", "--git-path", "shallow"); err == nil {
			head, cut, _ := strings.Cut(out, "\n")
			fmt.Fprintln(sum, head)
			if !filepath.IsAbs(cut) {
				cut = filepath.Join(h.Root(), cut)
			}
			if b, err := os.ReadFile(cut); err == nil { // fetching older commits changes no note and moves no HEAD
				fmt.Fprintf(sum, "shallow %s\n", b)
			}
		}
	}
	fmt.Fprintln(sum, h.Format, strings.Join(h.Exclude, ","))
	if st, err := os.Stat(hubSpecPath(h)); err == nil {
		fmt.Fprintf(sum, "spec %d %d\n", st.Size(), st.ModTime().UnixNano())
	}
	for _, root := range roots {
		filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
			if err != nil {
				return nil
			}
			if d.IsDir() {
				if p != root && (strings.HasPrefix(d.Name(), ".") || d.Name() == "node_modules") {
					return filepath.SkipDir
				}
				return nil
			}
			if strings.HasSuffix(p, ".md") || strings.HasSuffix(p, ".yaml") {
				if info, err := d.Info(); err == nil {
					fmt.Fprintf(sum, "%s %d %d\n", p, info.Size(), info.ModTime().UnixNano())
				}
			}
			return nil
		})
	}
	return hex.EncodeToString(sum.Sum(nil))[:16]
}

// notesCache is one hub's parsed notes under the fingerprint they were read at.
// readerVersion changes when readers produce different notes from the same files; a cache from another
// version is re-read. 2: frontmatter ids in every format. 3: author names. 4: ages from git history.
const readerVersion = 4

type notesCache struct {
	Reader      int        `json:"reader"`
	Fingerprint string     `json:"fingerprint"`
	Result      readResult `json:"result"`
	Roots       []string   `json:"roots,omitempty"` // the folders read; a check reuses them for repo-docs
}

func cachePath(name string) string { return filepath.Join(hubsDir(), name+".notes.json") }

func loadCache(name string) *notesCache {
	b, err := os.ReadFile(cachePath(name))
	if err != nil {
		return nil
	}
	var c notesCache
	if json.Unmarshal(b, &c) != nil {
		return nil
	}
	if c.Reader != readerVersion {
		return nil
	}
	return &c
}

func saveCache(name string, c notesCache) {
	c.Reader = readerVersion
	os.MkdirAll(hubsDir(), 0o755)
	b, err := json.Marshal(c)
	if err != nil {
		return
	}
	tmp := cachePath(name) + ".tmp"
	if os.WriteFile(tmp, b, 0o644) == nil {
		os.Rename(tmp, cachePath(name))
	}
}

// indexIsCurrent: the installed index has the columns this ctx reads.
func indexIsCurrent() bool {
	db, err := OpenIndex(filepath.Join(indexDir(), "index.db"))
	if err != nil {
		return false
	}
	defer db.Close()
	return currentIndex(db)
}

type prevState struct {
	Fingerprint, State, LastSync string
	Notes                        int
}

// previousStates reads each hub's fingerprint, state and note count from the installed index (empty when there is none).
func previousStates() map[string]prevState {
	out := map[string]prevState{}
	db, err := OpenIndex(filepath.Join(indexDir(), "index.db"))
	if err != nil {
		return out
	}
	defer db.Close()
	rows, err := db.Query(`SELECT name, fingerprint, state, COALESCE(last_sync,''), notes FROM hubs`)
	if err != nil {
		return out
	}
	defer rows.Close()
	for rows.Next() {
		var n string
		var p prevState
		if rows.Scan(&n, &p.Fingerprint, &p.State, &p.LastSync, &p.Notes) == nil {
			out[n] = p
		}
	}
	return out
}

// nestedExcludes keeps a hub from reading another hub that lives inside it (a project hub inside a vault):
// each other hub's root under one of h's roots becomes an exclude glob.
func nestedExcludes(h Hub, all []Hub) []string {
	var out []string
	for _, o := range all {
		or := o.Root()
		if o.Name == h.Name || or == "" {
			continue
		}
		for _, r := range h.Roots() {
			if rel, err := filepath.Rel(r, or); err == nil && rel != "." && !strings.HasPrefix(rel, "..") {
				out = append(out, filepath.ToSlash(rel)+"/**")
			}
		}
	}
	return out
}

// syncRoots are the folders a hub's reader reads. Finding repo-docs folders walks every code root for git
// repos (hundreds of milliseconds), so a check (no fetch) reuses the folders the last full sync found; new
// repos appear at the next full sync.
func syncRoots(h Hub, cache *notesCache, fetch bool) []string {
	if h.Format == "builtin:repo-docs" && !fetch && cache != nil && cache.Roots != nil {
		var out []string
		for _, d := range cache.Roots {
			if dirExists(d) {
				out = append(out, d)
			}
		}
		return out
	}
	return readRoots(h)
}

// readHubAt reads a hub from the given folders where the reader can take them (repo-docs), else from its own.
func readHubAt(h Hub, roots []string) readResult {
	if h.Format == "builtin:repo-docs" {
		return readRepoDocsAt(h, roots)
	}
	return readHub(h)
}

type syncOpts struct {
	Only  []string // hubs to fetch; empty means every hub (all hubs are still fingerprinted and indexed)
	Fetch bool     // fetch git hubs, regenerate the project map, refresh vectors; false re-reads only what is on disk
	Force bool     // write a new index even when nothing changed
	Wait  bool     // wait for a running sync (up to lockWait), then fail; false returns the installed index
	// NoVectors skips embedding (hub commands return when the keyword index is ready; the next sync embeds).
	NoVectors bool
}

// lockWait is how long an explicit sync waits for another one to finish.
var lockWait = 60 * time.Second

// noticeOut is where a sync tells the person that a hub now reads otherwise; stdout is for the program that ran it.
var noticeOut io.Writer = os.Stderr

// syncHubs brings hubs up to date and installs a new combined index when anything changed. While another sync
// holds the lock it returns the installed index untouched.
func syncHubs(o syncOpts) (*Manifest, error) {
	lock := filepath.Join(localCtxDir(), ".sync.lock")
	unlock, ok := lockFile(lock)
	for deadline := time.Now().Add(lockWait); !ok && o.Wait && time.Now().Before(deadline); {
		time.Sleep(100 * time.Millisecond)
		unlock, ok = lockFile(lock)
	}
	if !ok && o.Wait {
		return nil, fmt.Errorf("another ctx sync is running (%s); try again when it finishes", lock)
	}
	if !ok {
		m, err := verify(indexDir())
		if err != nil {
			return nil, fmt.Errorf("another ctx sync is running and there is no index yet")
		}
		return m, nil
	}
	defer unlock()
	cleanStalePending(time.Now())
	raw, err := loadHubs()
	if err != nil {
		return nil, err
	}
	only := map[string]bool{}
	for _, n := range o.Only {
		if findHub(raw, n) == nil {
			return nil, fmt.Errorf("no hub named %s (ctx hub list)", n)
		}
		only[n] = true
	}
	all := make([]Hub, len(raw))
	for i, h := range raw {
		all[i] = h.resolved()
	}
	prev := previousStates()
	changed := o.Force || !indexIsCurrent() || !fileExists(filepath.Join(indexDir(), "index.db")) || len(prev) != len(all)
	now := time.Now().UTC().Format(time.RFC3339)
	var states []hubState
	var vectors []vectorJob
	for _, h := range all {
		st := hubState{Hub: h, State: "ok"}
		p, had := prev[h.Name]
		if had {
			st.LastSync = p.LastSync
		}
		if h.Format == "query" {
			st.State, st.Fingerprint = "query", "query"
		} else {
			fetchNow := o.Fetch && (len(only) == 0 || only[h.Name])
			if h.Git != "" {
				if fetchNow {
					if st.State = fetchHub(h); hostAnswered(st.State) {
						for _, file := range blockListFiles {
							text, err := branchFile(h, file)
							if err != nil {
								st.State = "offline" // it no longer answers: the last copy stays, as after a failed fetch
								break
							}
							if err := keepSpec(fetchedPath(h.Name, file), text); err != nil {
								return nil, fmt.Errorf("could not keep the %s of hub %s: %w", file, h.Name, err)
							}
						}
					}
					if st.State == "ok" {
						st.LastSync = now
					}
					// The fetch is what can show that the hub's branch holds a request's commits, also in a hub made
					// read-only since, whose requests stay on the pending list until then. Skipped while
					// bin/ctx-promote holds the hub: it sweeps under its own lock.
					if isClone(h.Root()) {
						var heads map[string]string
						if hostAnswered(st.State) {
							heads = fetchRequestHeads(h)
						}
						if unlock, err := hubLockWithin(h.Name, 0); err == nil {
							sweepRequests(h, heads)
							unlock()
						}
					}
				} else if had && p.State != "missing" && p.State != "format-error" && p.State != "pending" {
					st.State = p.State // keep the last fetch's verdict (offline, auth, dirty …) until the next fetch
				}
			}
			if (h.Format == "draft" || h.Format == "local") && ownSpecPath(h) != "" {
				if h, err = adoptOwnSpec(h); err != nil {
					return nil, fmt.Errorf("could not switch hub %s to its own HUB.md: %w", h.Name, err)
				}
			}
			if fetchNow && h.Format == "builtin:ctx-personal" {
				writeProjectFiles(h.Root())
			}
			h.Exclude = append(append([]string{}, h.Exclude...), nestedExcludes(h, all)...)
			st.Hub = h
			cache := loadCache(h.Name)
			roots := syncRoots(h, cache, o.Fetch)
			// A folder or clone that should exist; a glob that matches nothing is simply empty (state ok).
			located := (h.Path != "" && !hasGlob(h.Path)) || h.Git != ""
			switch {
			case len(roots) == 0 && located && cache != nil:
				st.Result, st.Fingerprint = cache.Result, cache.Fingerprint
				if st.State == "ok" {
					st.State = "missing"
				}
			case len(roots) == 0 && located:
				st.Fingerprint = "none"
				if st.State == "ok" {
					st.State = "missing"
					if h.Git != "" {
						st.State = "pending"
					}
				}
			default:
				st.Fingerprint = fingerprint(h, roots)
				if cache != nil && cache.Fingerprint == st.Fingerprint {
					st.Result = cache.Result
					if !slices.Equal(cache.Roots, roots) {
						saveCache(h.Name, notesCache{Fingerprint: st.Fingerprint, Result: st.Result, Roots: roots})
					}
				} else {
					st.Result = readHubAt(h, roots)
					saveCache(h.Name, notesCache{Fingerprint: st.Fingerprint, Result: st.Result, Roots: roots})
				}
				if o.Fetch && !o.NoVectors && h.vectorsOn() {
					vectors = append(vectors, vectorJob{h, roots, st.Fingerprint})
				}
			}
			if st.Result.Warning != "" && st.State == "ok" {
				st.State = "format-error"
			}
			// Before the index is installed: no note is searchable while its hub's list is not kept.
			if err := keepSyncedSpec(h); err != nil {
				return nil, fmt.Errorf("could not keep the HUB.md of hub %s: %w", h.Name, err)
			}
		}
		if !had || p.Fingerprint != st.Fingerprint || p.State != st.State {
			changed = true
		}
		states = append(states, st)
	}
	var m *Manifest
	if !changed {
		m, err = verify(indexDir())
	} else {
		m, err = installIndex(states)
	}
	if err != nil {
		return nil, err
	}
	unlock()
	runVectors(vectors)
	return m, nil
}

func installIndex(states []hubState) (*Manifest, error) {
	stage, err := newStage(indexDir())
	if err != nil {
		return nil, err
	}
	m, err := writeIndex(stage, states)
	if err != nil {
		os.RemoveAll(stage)
		return nil, err
	}
	if err := swapIn(stage, indexDir()); err != nil {
		return nil, err
	}
	return m, nil
}

type vectorJob struct {
	hub   Hub
	roots []string
	fp    string
}

// runVectors embeds changed vector hubs after the new index is installed and the sync lock is released, so
// keyword search and other syncs never wait on Ollama. Its own lock keeps two runs off one vex database; when
// another run holds it, this one skips (that run, or the next sync, covers it).
func runVectors(jobs []vectorJob) {
	if len(jobs) == 0 {
		return
	}
	unlock, ok := lockFile(filepath.Join(localCtxDir(), ".vectors.lock"))
	if !ok {
		return
	}
	defer unlock()
	for _, j := range jobs {
		indexVectors(j.hub, j.roots, j.fp)
	}
}

// hubSummary is one line per sync: each hub's note count, with its state when it is not ok.
func hubSummary() string {
	db, err := OpenIndex(filepath.Join(indexDir(), "index.db"))
	if err != nil {
		return ""
	}
	defer db.Close()
	rows, err := db.Query(`SELECT name, notes, state FROM hubs ORDER BY (visibility='team') DESC, name`)
	if err != nil {
		return ""
	}
	defer rows.Close()
	var parts []string
	for rows.Next() {
		var name, state string
		var n int
		if rows.Scan(&name, &n, &state) != nil {
			continue
		}
		p := fmt.Sprintf("%s %d", name, n)
		if state == "query" {
			p = name + " (query)"
		} else if state != "ok" {
			p += " (" + state + ")"
		}
		parts = append(parts, p)
	}
	return strings.Join(parts, " · ")
}

// adoptOwnSpec switches a hub that ctx reads without a HUB.md, or by the draft the person accepted, to the HUB.md its
// folder holds now: a teammate pushed it, or bin/ctx-promote pushed the draft. The accepted draft goes, unless it holds
// a block term that file does not; then its list still counts (draftOnlyTerms). It returns the hub as it now reads.
func adoptOwnSpec(h Hub) (Hub, error) {
	hs, err := loadHubs() // read again: a fetch can take minutes, and the person may have changed the registry meanwhile
	if err != nil {
		return h, err
	}
	raw := findHub(hs, h.Name)
	if raw == nil {
		return h, nil
	}
	if raw.Format != h.Format { // the person's own change, or no format in the registry
		h.Format = raw.resolved().Format
		return h, nil
	}
	wasAccepted := h.Format == "local"
	raw.Format, h.Format = "hub", "hub"
	if err := saveHubs(hs); err != nil {
		return h, err
	}
	notice := "ctx: hub " + h.Name + " now has its own HUB.md, and ctx reads the hub by it"
	if wasAccepted {
		notice += " instead of the draft you accepted"
	}
	if writableHub(h) {
		notice += "; notes can be filed there now"
	}
	fmt.Fprintln(noticeOut, notice)
	if !wasAccepted {
		return h, nil
	}
	// Last, and only when both lists can be read: until then the draft may hold the only copy of a term.
	own, err := ownBlockList(h)
	if err != nil {
		return h, nil
	}
	if kept, err := draftOnlyTerms(h, own); err == nil && len(kept) == 0 {
		os.Remove(acceptedSpecPath(h.Name))
	}
	if l := keptTermsLine(h); l != "" {
		fmt.Fprintln(noticeOut, "ctx: "+l)
	}
	return h, nil
}

// cleanStalePending removes session folders untouched for 7 days: they hold raw text, secrets included.
func cleanStalePending(now time.Time) {
	base := filepath.Join(localCtxDir(), "pending")
	ents, err := os.ReadDir(base)
	if err != nil {
		return
	}
	for _, e := range ents {
		if info, err := e.Info(); err == nil && e.IsDir() && now.Sub(info.ModTime()) > 7*24*time.Hour {
			os.RemoveAll(filepath.Join(base, e.Name()))
		}
	}
}
