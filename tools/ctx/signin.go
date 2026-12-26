package main

import (
	"fmt"
	"net/url"
	"path/filepath"
	"strings"
	"time"
)

// splitGitAddress gives the host and the path of a git address: git@host:path, ssh://[user@]host[:port]/path
// and https://[user@]host/path. A local path or a file:// address has no host and comes back whole as path.
func splitGitAddress(addr string) (host, path string) {
	addr = strings.TrimSpace(addr)
	if strings.Contains(addr, "://") {
		if u, err := url.Parse(addr); err == nil && u.Hostname() != "" {
			return strings.ToLower(u.Hostname()), u.Path
		}
		return "", addr
	}
	// The scp form: a colon before any slash, so ./a:b and /a:b stay paths.
	if i := strings.Index(addr, ":"); i > 0 && !strings.Contains(addr[:i], "/") {
		host = addr[:i]
		if j := strings.LastIndex(host, "@"); j >= 0 {
			host = host[j+1:]
		}
		return strings.ToLower(host), addr[i+1:]
	}
	return "", addr
}

// gitHost is the host a git address names; "" when it names none.
func gitHost(addr string) string {
	host, _ := splitGitAddress(addr)
	return host
}

// repoKey is the same for two addresses of one repository: the https and the ssh address, with or without
// .git or a trailing slash. A second hub on an address already registered would clone the repository twice.
func repoKey(addr string) string {
	host, path := splitGitAddress(addr)
	path = strings.TrimSuffix(strings.TrimRight(path, "/"), ".git")
	if host == "" {
		return path
	}
	return host + "/" + strings.TrimLeft(path, "/")
}

// signInMissing says what a refusal by git means (state auth). ctx keeps no credentials: it runs git, which
// signs in with the person's own SSH key or credential helper, so the repair is on git's side.
func signInMissing(addr string) string {
	if host := gitHost(addr); host != "" {
		return "git's own sign-in for " + host + " is missing, or it cannot read this repository"
	}
	return "git was refused access to this repository"
}

// notFetchedWarnings is one line per git hub whose last fetch git refused, naming the host to sign in to.
func notFetchedWarnings(hs []*Hub, states map[string]prevState) []string {
	var out []string
	for _, h := range hs {
		if h.Git != "" && states[h.Name].State == "auth" {
			out = append(out, fmt.Sprintf("hub %s (%s) was not fetched: %s", h.Name, h.Git, signInMissing(h.Git)))
		}
	}
	return out
}

// hubAddWait is how long a hub add waits for another one to finish: its clone may take git's whole timeout.
var hubAddWait = gitTimeout + 30*time.Second

// lockHubAdd lets one hub add run at a time. The plugin's mod runs one at every session start, and two that
// clone the same address at once would share a folder, which a failed clone removes.
func lockHubAdd() (func(), error) {
	p := filepath.Join(localCtxDir(), ".hub-add.lock")
	unlock, ok := lockFile(p)
	for deadline := time.Now().Add(hubAddWait); !ok && time.Now().Before(deadline); {
		time.Sleep(100 * time.Millisecond)
		unlock, ok = lockFile(p)
	}
	if !ok {
		return nil, fmt.Errorf("another ctx hub add is running (%s); try again when it finishes", p)
	}
	return unlock, nil
}
