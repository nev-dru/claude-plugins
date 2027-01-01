package main

import (
	"path"
	"sort"
	"strings"
	"time"

	"github.com/bmatcuk/doublestar/v4"
)

// learnRepair is a repair the script found with no model: a check failed, later commits changed code and not
// the check, and the check passed on the request's last commit.
type learnRepair struct {
	ID      string   `json:"id"`
	Request string   `json:"request"`
	URL     string   `json:"url"`
	Check   string   `json:"check"`
	Failed  string   `json:"failed"`
	Passed  string   `json:"passed"`
	Files   []string `json:"files"`
}

// checkDefinitions are the files that say what a check runs, in any state: one of them changing between the
// failure and the pass means the check itself may have been changed to pass.
var checkDefinitions = []string{
	".github/workflows/**", ".github/actions/**", ".gitlab-ci.yml", ".gitlab-ci.yaml", ".gitlab/ci/**", "**/.gitlab-ci*.y*ml",
	".circleci/**", "Jenkinsfile", "azure-pipelines.y*ml", "**/Makefile", "**/makefile", "**/GNUmakefile", "**/*.mk",
	"**/tox.ini", "**/noxfile.py", "**/pytest.ini", "**/conftest.py", "**/.golangci.y*ml", "**/.eslintrc*", "**/eslint.config.*",
	"**/jest.config.*", "**/vitest.config.*", "**/.rubocop.yml", "**/ruff.toml", "**/.ruff.toml", "**/.flake8", "**/mypy.ini",
	"**/.pre-commit-config.yaml", "**/lefthook.y*ml",
}

// testFiles are tests a check runs. One that already existed and was edited, moved or removed may have been
// weakened; a new one cannot make an old failure pass.
var testFiles = []string{
	"**/test/**", "**/tests/**", "**/__tests__/**", "**/spec/**", "**/testdata/**", "**/__snapshots__/**", "**/e2e/**",
	"**/*_test.*", "**/*.test.*", "**/*.spec.*", "**/test_*.*", "**/*_spec.rb", "**/*Test.java", "**/*Tests.cs", "**/*.snap",
}

func matchAny(globs []string, file string) bool {
	file = strings.TrimPrefix(path.Clean("/"+file), "/")
	for _, g := range globs {
		if ok, _ := doublestar.Match(g, file); ok {
			return true
		}
		if rest, found := strings.CutPrefix(g, "**/"); found {
			if ok, _ := doublestar.Match(rest, file); ok {
				return true
			}
		}
	}
	return false
}

// editsCheck reports a changed file that may have changed what the check asks: its definition in any state, a
// path the person named, or a test that existed before.
func editsCheck(f learnFile, extra []string) bool {
	if matchAny(checkDefinitions, f.Path) || matchAny(extra, f.Path) {
		return true
	}
	return f.Status != "added" && matchAny(testFiles, f.Path)
}

// findRepair applies the rule to one merged request. The same check failed on an earlier commit and passed on
// the request's last commit; between the two, files changed and none of them was the check. A check that both
// failed and passed on one commit is flaky and never counts: a pass needs a new commit. Where several checks
// qualify, the one that passed last is taken. notes say what kept a failed-then-passed check from counting.
func findRepair(r learnRequest, changed func(from, to string) ([]learnFile, error), extra []string) (*learnRepair, []string) {
	type commitRuns struct {
		failed, passed bool
		failedAt       time.Time
		passedAt       time.Time
	}
	byCheck := map[string]map[string]*commitRuns{}
	for _, run := range r.Runs {
		if run.Result != "pass" && run.Result != "fail" {
			continue
		}
		commits := byCheck[run.Check]
		if commits == nil {
			commits = map[string]*commitRuns{}
			byCheck[run.Check] = commits
		}
		c := commits[run.SHA]
		if c == nil {
			c = &commitRuns{}
			commits[run.SHA] = c
		}
		if run.Result == "fail" {
			c.failed = true
			if run.At.After(c.failedAt) {
				c.failedAt = run.At
			}
		} else {
			c.passed = true
			if run.At.After(c.passedAt) {
				c.passedAt = run.At
			}
		}
	}
	type candidate struct {
		check, failed string
		passedAt      time.Time
	}
	var cands []candidate
	var notes []string
	for check, commits := range byCheck {
		head := commits[r.Head]
		if head == nil || !head.passed {
			continue
		}
		flaky := false
		var failed string
		var failedAt time.Time
		for sha, c := range commits {
			if c.failed && c.passed {
				flaky = true
			}
			if c.failed && sha != r.Head && (failed == "" || c.failedAt.After(failedAt)) {
				failed, failedAt = sha, c.failedAt
			}
		}
		if flaky {
			notes = append(notes, "a check failed and passed on the same commit, so its later pass is not counted as a repair")
			continue
		}
		if failed != "" {
			cands = append(cands, candidate{check, failed, head.passedAt})
		}
	}
	sort.Slice(cands, func(i, j int) bool {
		if !cands[i].passedAt.Equal(cands[j].passedAt) {
			return cands[i].passedAt.After(cands[j].passedAt)
		}
		return cands[i].check < cands[j].check
	})
	between := map[string][]learnFile{}
	for _, c := range cands {
		files, ok := between[c.failed]
		if !ok {
			var err error
			if files, err = changed(c.failed, r.Head); err != nil {
				notes = append(notes, "the changes between a failed check and its pass could not be read ("+err.Error()+")")
				continue
			}
			between[c.failed] = files
		}
		if len(files) == 0 {
			continue
		}
		edited := false
		var names []string
		for _, f := range files {
			if editsCheck(f, extra) {
				edited = true
				break
			}
			names = append(names, f.Path)
		}
		if edited {
			notes = append(notes, "a check passed after its own definition or tests changed, which is not counted as a repair")
			continue
		}
		return &learnRepair{Check: c.check, Failed: c.failed, Passed: r.Head, Files: names}, notes
	}
	return nil, dedupe(notes)
}

func dedupe(list []string) []string {
	seen := map[string]bool{}
	var out []string
	for _, s := range list {
		if !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	return out
}
