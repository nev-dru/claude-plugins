package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/url"
	"os"
	"os/exec"
	"regexp"
	"sort"
	"strings"
	"time"
)

// glabProgram is GitLab's own command line program, looked up on the PATH; tests name a stand-in.
var glabProgram = "glab"

const (
	learnPerPage = 100
	// learnMaxPages bounds one list: a project with more than a thousand updates since its last run is cut there.
	learnMaxPages = 10
	// learnCheckedCommits is how many of a request's newest commits, or pipelines, have their check results read.
	learnCheckedCommits = 10
)

var learnTimeout = time.Minute

// learnAPI asks a host's API one GET through the host's own program, which holds the person's sign-in: ctx
// never sees a token, and reads only what that sign-in may read.
func learnAPI(kind, host, path string) ([]byte, error) {
	program, env := ghProgram, "GH_PROMPT_DISABLED=1"
	if kind == "gitlab" {
		program, env = glabProgram, "GLAB_NO_PROMPT=1"
	}
	bin, err := exec.LookPath(program)
	if err != nil {
		return nil, fmt.Errorf("%s is not installed: ctx reads %s through it, under your own sign-in", program, host)
	}
	ctx, cancel := context.WithTimeout(context.Background(), learnTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, bin, "api", "--hostname", host, path)
	cmd.Env = append(os.Environ(), env, "NO_COLOR=1")
	var out, errOut bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &errOut
	if err := cmd.Run(); err != nil {
		return nil, errors.New(apiRefusal(program, out.String(), errOut.String()))
	}
	return out.Bytes(), nil
}

var apiMessageRe = regexp.MustCompile(`"message"\s*:\s*"([^"]{1,160})"`)

// apiRefusal is one line saying why the host's program failed: the host's own message when it gave one.
func apiRefusal(program, out, errOut string) string {
	if m := apiMessageRe.FindStringSubmatch(out + errOut); m != nil {
		return program + ": " + m[1]
	}
	for _, l := range strings.Split(errOut+"\n"+out, "\n") {
		if l = strings.TrimSpace(l); l != "" {
			return program + ": " + oneLine(l, 160)
		}
	}
	return program + " failed"
}

// apiList reads every page of a list, up to learnMaxPages. more is true when it stopped at that bound. keep is
// asked after each page and ends the reading early when it returns false.
func apiList[T any](kind, host, path string, keep func(page []T) bool) (all []T, more bool, err error) {
	sep := "?"
	if strings.Contains(path, "?") {
		sep = "&"
	}
	for page := 1; page <= learnMaxPages; page++ {
		b, err := learnAPI(kind, host, fmt.Sprintf("%s%sper_page=%d&page=%d", path, sep, learnPerPage, page))
		if err != nil {
			return all, false, err
		}
		got, err := decodePages[T](b)
		if err != nil {
			return all, false, fmt.Errorf("%s gave an answer that is no list", host)
		}
		all = append(all, got...)
		if len(got) < learnPerPage || (keep != nil && !keep(got)) {
			return all, false, nil
		}
	}
	return all, true, nil
}

// decodePages reads one JSON list, or several one after another: a host's program may join pages that way.
func decodePages[T any](b []byte) ([]T, error) {
	var all []T
	dec := json.NewDecoder(bytes.NewReader(b))
	for {
		var page []T
		if err := dec.Decode(&page); err == io.EOF {
			return all, nil
		} else if err != nil {
			return nil, err
		}
		all = append(all, page...)
	}
}

func apiOne(kind, host, path string, v any) error {
	b, err := learnAPI(kind, host, path)
	if err != nil {
		return err
	}
	return json.Unmarshal(b, v)
}

func parseTime(s string) time.Time {
	t, _ := time.Parse(time.RFC3339, s)
	return t.UTC()
}

// ---- GitHub ----

type githubHost struct{}

type ghUser struct {
	Login string `json:"login"`
	Type  string `json:"type"`
}

func (u ghUser) bot() bool { return u.Type == "Bot" || strings.HasSuffix(u.Login, "[bot]") }

func (githubHost) merged(p learnProject, since time.Time) ([]learnRequest, error) {
	type pull struct {
		Number    int    `json:"number"`
		Title     string `json:"title"`
		Body      string `json:"body"`
		URL       string `json:"html_url"`
		MergedAt  string `json:"merged_at"`
		UpdatedAt string `json:"updated_at"`
		User      ghUser `json:"user"`
		Head      struct {
			SHA string `json:"sha"`
		} `json:"head"`
		Base struct {
			Ref string `json:"ref"`
		} `json:"base"`
	}
	// Newest update first: reading stops at the first page whose last pull request was not touched since.
	pulls, _, err := apiList("github", p.Host, "repos/"+p.Path+"/pulls?state=closed&sort=updated&direction=desc", func(page []pull) bool {
		return !parseTime(page[len(page)-1].UpdatedAt).Before(since)
	})
	if err != nil {
		return nil, err
	}
	var out []learnRequest
	for _, pl := range pulls {
		at := parseTime(pl.MergedAt)
		if pl.MergedAt == "" || at.Before(since) {
			continue
		}
		out = append(out, learnRequest{Project: p, Number: pl.Number, URL: pl.URL, Title: pl.Title, Description: pl.Body,
			Author: pl.User.Login, MergedAt: at, Head: pl.Head.SHA, Target: pl.Base.Ref})
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].MergedAt.Before(out[j].MergedAt) })
	return out, nil
}

func (githubHost) fill(r *learnRequest) error {
	p, base := r.Project, fmt.Sprintf("repos/%s/pulls/%d", r.Project.Path, r.Number)
	type comment struct {
		Body string `json:"body"`
		Path string `json:"path"`
		User ghUser `json:"user"`
	}
	for _, path := range []string{base + "/comments", fmt.Sprintf("repos/%s/issues/%d/comments", p.Path, r.Number)} {
		list, more, err := apiList[comment]("github", p.Host, path, nil)
		if err != nil {
			return fmt.Errorf("its comments could not be read (%s)", err)
		}
		if more {
			r.Unread = append(r.Unread, "comments past the first thousand")
		}
		for _, c := range list {
			r.Comments = append(r.Comments, learnComment{Who: c.User.Login, Bot: c.User.bot(), Path: c.Path, Body: c.Body})
		}
	}
	type review struct {
		Body  string `json:"body"`
		State string `json:"state"`
		User  ghUser `json:"user"`
	}
	reviews, _, err := apiList[review]("github", p.Host, base+"/reviews", nil)
	if err != nil {
		return fmt.Errorf("its reviews could not be read (%s)", err)
	}
	for _, v := range reviews {
		body := v.Body
		if v.State == "CHANGES_REQUESTED" && strings.TrimSpace(body) != "" {
			body = "(changes requested) " + body
		}
		r.Comments = append(r.Comments, learnComment{Who: v.User.Login, Bot: v.User.bot(), Body: body})
	}
	type commit struct {
		SHA    string `json:"sha"`
		Commit struct {
			Message string `json:"message"`
			Author  struct {
				Name string `json:"name"`
			} `json:"author"`
		} `json:"commit"`
		Author *ghUser `json:"author"`
	}
	commits, _, err := apiList[commit]("github", p.Host, base+"/commits", nil)
	if err != nil {
		return fmt.Errorf("its commits could not be read (%s)", err)
	}
	for _, c := range commits {
		r.Commits = append(r.Commits, learnCommit{SHA: c.SHA, Title: firstLine(c.Commit.Message)})
		r.People = append(r.People, c.Commit.Author.Name)
		if c.Author != nil {
			r.People = append(r.People, c.Author.Login)
		}
	}
	type file struct {
		Name   string `json:"filename"`
		Status string `json:"status"`
		Patch  string `json:"patch"`
	}
	files, more, err := apiList[file]("github", p.Host, base+"/files", nil)
	if err != nil {
		return fmt.Errorf("its changes could not be read (%s)", err)
	}
	if more {
		r.Unread = append(r.Unread, "changed files past the first thousand")
	}
	for _, f := range files {
		r.Files = append(r.Files, learnFile{Path: f.Name, Status: githubStatus(f.Status), Patch: f.Patch})
	}
	checked := r.Commits
	if len(checked) > learnCheckedCommits {
		checked = checked[len(checked)-learnCheckedCommits:]
		r.Unread = append(r.Unread, fmt.Sprintf("check results before its last %d commits", learnCheckedCommits))
	}
	for _, c := range checked {
		var got struct {
			Runs []struct {
				Name       string `json:"name"`
				Status     string `json:"status"`
				Conclusion string `json:"conclusion"`
				Completed  string `json:"completed_at"`
			} `json:"check_runs"`
		}
		// filter=all: a rerun on the same commit is what shows a flaky check.
		if err := apiOne("github", p.Host, fmt.Sprintf("repos/%s/commits/%s/check-runs?filter=all&per_page=%d", p.Path, c.SHA, learnPerPage), &got); err != nil {
			return fmt.Errorf("its check results could not be read (%s)", err)
		}
		for _, run := range got.Runs {
			res := "other"
			switch run.Conclusion {
			case "success":
				res = "pass"
			case "failure", "timed_out":
				res = "fail"
			}
			r.Runs = append(r.Runs, learnRun{Check: run.Name, SHA: c.SHA, Result: res, At: parseTime(run.Completed)})
		}
	}
	return nil
}

func githubStatus(s string) string {
	switch s {
	case "added", "removed", "renamed":
		return s
	}
	return "modified"
}

func (githubHost) changed(p learnProject, from, to string) ([]learnFile, error) {
	var got struct {
		Files []struct {
			Name   string `json:"filename"`
			Status string `json:"status"`
		} `json:"files"`
	}
	if err := apiOne("github", p.Host, fmt.Sprintf("repos/%s/compare/%s...%s?per_page=1", p.Path, from, to), &got); err != nil {
		return nil, err
	}
	var out []learnFile
	for _, f := range got.Files {
		out = append(out, learnFile{Path: f.Name, Status: githubStatus(f.Status)})
	}
	return out, nil
}

func (githubHost) file(p learnProject, path, ref string) ([]byte, error) {
	var got struct {
		Content  string `json:"content"`
		Encoding string `json:"encoding"`
	}
	if err := apiOne("github", p.Host, fmt.Sprintf("repos/%s/contents/%s?ref=%s", p.Path, escapePath(path), url.QueryEscape(ref)), &got); err != nil {
		return nil, err
	}
	if got.Encoding != "base64" {
		return nil, fmt.Errorf("%s is too large to read", path)
	}
	return base64.StdEncoding.DecodeString(strings.ReplaceAll(got.Content, "\n", ""))
}

func escapePath(p string) string {
	parts := strings.Split(p, "/")
	for i, s := range parts {
		parts[i] = url.PathEscape(s)
	}
	return strings.Join(parts, "/")
}

// ---- GitLab ----

type gitlabHost struct{}

type glUser struct {
	Username string `json:"username"`
	Name     string `json:"name"`
	Bot      bool   `json:"bot"`
}

// GitLab names the accounts of its access tokens and service accounts this way.
var gitlabBotRe = regexp.MustCompile(`^(project|group)_\d+_bot(_|$)|^service_account_|^(gitlab-bot|ghost)$`)

func (u glUser) bot() bool { return u.Bot || gitlabBotRe.MatchString(u.Username) }

func glProject(p learnProject) string { return "projects/" + url.PathEscape(p.Path) }

func (gitlabHost) merged(p learnProject, since time.Time) ([]learnRequest, error) {
	type mr struct {
		IID         int    `json:"iid"`
		Title       string `json:"title"`
		Description string `json:"description"`
		URL         string `json:"web_url"`
		MergedAt    string `json:"merged_at"`
		SHA         string `json:"sha"`
		Target      string `json:"target_branch"`
		Author      glUser `json:"author"`
	}
	path := fmt.Sprintf("%s/merge_requests?state=merged&order_by=updated_at&sort=desc&updated_after=%s", glProject(p), url.QueryEscape(since.Format(time.RFC3339)))
	list, _, err := apiList[mr]("gitlab", p.Host, path, nil)
	if err != nil {
		return nil, err
	}
	var out []learnRequest
	for _, m := range list {
		at := parseTime(m.MergedAt)
		if m.MergedAt == "" || at.Before(since) {
			continue
		}
		out = append(out, learnRequest{Project: p, Number: m.IID, URL: m.URL, Title: m.Title, Description: m.Description,
			Author: m.Author.Username, MergedAt: at, Head: m.SHA, Target: m.Target, People: []string{m.Author.Name}})
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].MergedAt.Before(out[j].MergedAt) })
	return out, nil
}

func (gitlabHost) fill(r *learnRequest) error {
	p, base := r.Project, fmt.Sprintf("%s/merge_requests/%d", glProject(r.Project), r.Number)
	type note struct {
		Body     string `json:"body"`
		System   bool   `json:"system"`
		Author   glUser `json:"author"`
		Position *struct {
			NewPath string `json:"new_path"`
		} `json:"position"`
	}
	notes, more, err := apiList[note]("gitlab", p.Host, base+"/notes?sort=asc&order_by=created_at", nil)
	if err != nil {
		// gitlab.com answers a request's comments only to a signed-in reader, also on a public project, while it
		// answers the rest to anyone: the rest is still read, and the request says what is missing.
		r.Unread = append(r.Unread, fmt.Sprintf("its comments could not be read (%s)", err))
	}
	if more {
		r.Unread = append(r.Unread, "comments past the first thousand")
	}
	for _, n := range notes {
		c := learnComment{Who: n.Author.Username, Name: n.Author.Name, Bot: n.Author.bot(), System: n.System, Body: n.Body}
		if n.Position != nil {
			c.Path = n.Position.NewPath
		}
		r.Comments = append(r.Comments, c)
	}
	type commit struct {
		ID     string `json:"id"`
		Title  string `json:"title"`
		Author string `json:"author_name"`
	}
	commits, _, err := apiList[commit]("gitlab", p.Host, base+"/commits", nil)
	if err != nil {
		return fmt.Errorf("its commits could not be read (%s)", err)
	}
	inRequest := map[string]bool{}
	for i := len(commits) - 1; i >= 0; i-- { // GitLab lists the newest first
		r.Commits = append(r.Commits, learnCommit{SHA: commits[i].ID, Title: commits[i].Title})
		r.People = append(r.People, commits[i].Author)
		inRequest[commits[i].ID] = true
	}
	type diff struct {
		New     string `json:"new_path"`
		Old     string `json:"old_path"`
		Added   bool   `json:"new_file"`
		Deleted bool   `json:"deleted_file"`
		Renamed bool   `json:"renamed_file"`
		Diff    string `json:"diff"`
	}
	diffs, more, err := apiList[diff]("gitlab", p.Host, base+"/diffs", nil)
	if err != nil {
		return fmt.Errorf("its changes could not be read (%s)", err)
	}
	if more {
		r.Unread = append(r.Unread, "changed files past the first thousand")
	}
	for _, d := range diffs {
		r.Files = append(r.Files, learnFile{Path: d.New, Status: gitlabStatus(d.Added, d.Deleted, d.Renamed), Patch: d.Diff})
	}
	type pipeline struct {
		ID      int    `json:"id"`
		SHA     string `json:"sha"`
		Project int    `json:"project_id"`
	}
	pipes, _, err := apiList[pipeline]("gitlab", p.Host, base+"/pipelines", nil)
	if err != nil {
		return fmt.Errorf("its pipelines could not be read (%s)", err)
	}
	if len(pipes) > learnCheckedCommits { // newest first
		pipes = pipes[:learnCheckedCommits]
		r.Unread = append(r.Unread, fmt.Sprintf("pipeline results before its last %d pipelines", learnCheckedCommits))
	}
	for _, pl := range pipes {
		sha := pl.SHA
		if !inRequest[sha] {
			// A merged results pipeline runs on a commit GitLab makes for it, whose second parent is the
			// request's own commit.
			var c struct {
				Parents []string `json:"parent_ids"`
			}
			if err := apiOne("gitlab", p.Host, fmt.Sprintf("%s/repository/commits/%s", glProject(p), sha), &c); err == nil && len(c.Parents) == 2 {
				sha = c.Parents[1]
			}
		}
		type job struct {
			Name     string `json:"name"`
			Status   string `json:"status"`
			Finished string `json:"finished_at"`
			Allowed  bool   `json:"allow_failure"`
		}
		// A request from a fork runs its pipelines in the fork, and the host answers their jobs only there.
		in := glProject(p)
		if pl.Project != 0 {
			in = fmt.Sprintf("projects/%d", pl.Project)
		}
		// include_retried: a retried job on the same commit is what shows a flaky check.
		jobs, _, err := apiList[job]("gitlab", p.Host, fmt.Sprintf("%s/pipelines/%d/jobs?include_retried=true", in, pl.ID), nil)
		if err != nil {
			// A fork the sign-in may not read keeps its jobs; the request's other pipelines are still read.
			r.Unread = appendUnique(r.Unread, fmt.Sprintf("the jobs of a pipeline could not be read (%s)", err))
			continue
		}
		for _, j := range jobs {
			res := "other"
			switch {
			case j.Status == "success":
				res = "pass"
			case j.Status == "failed" && !j.Allowed:
				res = "fail"
			}
			r.Runs = append(r.Runs, learnRun{Check: j.Name, SHA: sha, Result: res, At: parseTime(j.Finished)})
		}
	}
	return nil
}

func gitlabStatus(added, deleted, renamed bool) string {
	switch {
	case added:
		return "added"
	case deleted:
		return "removed"
	case renamed:
		return "renamed"
	}
	return "modified"
}

func (gitlabHost) changed(p learnProject, from, to string) ([]learnFile, error) {
	var got struct {
		Diffs []struct {
			New     string `json:"new_path"`
			Added   bool   `json:"new_file"`
			Deleted bool   `json:"deleted_file"`
			Renamed bool   `json:"renamed_file"`
		} `json:"diffs"`
	}
	// straight: the two commits themselves are compared, which still holds after the branch was rebased.
	if err := apiOne("gitlab", p.Host, fmt.Sprintf("%s/repository/compare?from=%s&to=%s&straight=true", glProject(p), from, to), &got); err != nil {
		return nil, err
	}
	var out []learnFile
	for _, d := range got.Diffs {
		out = append(out, learnFile{Path: d.New, Status: gitlabStatus(d.Added, d.Deleted, d.Renamed)})
	}
	return out, nil
}

func (gitlabHost) file(p learnProject, path, ref string) ([]byte, error) {
	var got struct {
		Content  string `json:"content"`
		Encoding string `json:"encoding"`
	}
	if err := apiOne("gitlab", p.Host, fmt.Sprintf("%s/repository/files/%s?ref=%s", glProject(p), url.PathEscape(path), url.QueryEscape(ref)), &got); err != nil {
		return nil, err
	}
	if got.Encoding != "base64" {
		return nil, fmt.Errorf("%s could not be read", path)
	}
	return base64.StdEncoding.DecodeString(got.Content)
}
