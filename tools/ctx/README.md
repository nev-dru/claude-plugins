# ctx

The command-line program behind the [`ctx` plugin](../../ctx): it indexes hubs of notes (git repositories, folders, Claude memory), searches them, and files new notes into them.
The plugin's skills and mod run it through the `bin/ctx` shim; the plugin's README describes what it does for a session.

The source lives here, outside the plugin's folder, so installing the plugin does not copy Go source.

## Build and test

Needs Go, at the version `go.mod` names. Nothing else: no sign-in, no token.

```
make check    # go vet, go test and the release and pin scripts' tests
make build    # build/ctx for this computer
build/ctx version
```

`ctx hub new` writes a check that names a release, which a build cannot know about itself: the plugin's shim hands it over in `CTX_PIN`.
To run it from a build of your own, set `CTX_PIN=../../ctx/bin/ctx.pin`. The files it writes are in `newhub/`.

The tests create their own git repositories and home folders in temporary directories. They need `git` on the PATH, and `python3` for the stand-in GitLab and GitHub that the `ctx learn` tests read: commands in [`ctx/evals/learn/standin`](../../ctx/evals/learn/standin) that answer from a file of invented merged requests.

## Releases

Every push to `main` that changes this folder publishes a release holding:

| File | What it is |
|---|---|
| `ctx-darwin-arm64` | macOS, Apple silicon |
| `ctx-darwin-amd64` | macOS, Intel |
| `ctx-linux-amd64` | Linux, x86-64 |
| `SHA256SUMS` | checksums of the three |
| `THIRD_PARTY_LICENSES.txt` | licence texts of the modules compiled in |

The tag names the source, not the commit: `ctx-` plus the first 12 hex digits of this folder's git tree id.

```
git rev-parse HEAD:tools/ctx | cut -c1-12
```

So the tag of a change is known before it merges, and a push that leaves this folder unchanged publishes nothing.
`make dist` builds the three binaries and `SHA256SUMS` into `dist/`; with the Go version `go.mod` names it gives the checksums the release publishes.
A published file is never replaced.

## The plugin's pin

The plugin's shim (`ctx/bin/ctx`) downloads the build that `ctx/bin/ctx.pin` names and checks it against the checksums in that file: the release tag on the first line, then one line per platform.
A change to this folder changes the tag, so the same pull request writes the pin again:

```
git commit ...    # the change to tools/ctx
make pin          # builds dist/ and writes ../../ctx/bin/ctx.pin
                  # raise "version" in ../../ctx/.claude-plugin/plugin.json
git commit ...    # the pin and the plugin's version
```

Claude Code keeps an installed plugin on the version its `plugin.json` names until that version changes, so a new pin under the old version reaches nobody who already has the plugin.

CI runs `make pin-check` on every change and fails when the pin does not name this folder's source and the checksums it builds.
So the plugin on `main` always runs the build of the source beside it, and the release with that tag is published a few minutes after the merge.

## Licence

[MIT](LICENSE).
The binaries also contain the third-party modules listed in [`licenses.tsv`](licenses.tsv), each under a licence that allows it; every release carries their full texts as `THIRD_PARTY_LICENSES.txt`.
`make licenses-check` fails when a dependency or a licence text changes, until the new text has been read and its line updated.
