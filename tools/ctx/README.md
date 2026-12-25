# ctx

The command-line program behind the [`ctx` plugin](../../ctx): it indexes hubs of notes (git repositories, folders, Claude memory), searches them, and files new notes into them.
The plugin's skills and mod run it through the `bin/ctx` shim; the plugin's README describes what it does for a session.

The source lives here, outside the plugin's folder, so installing the plugin does not copy Go source.

## Build and test

Needs Go, at the version `go.mod` names. Nothing else: no sign-in, no token.

```
make check    # go vet, go test and the release script's test
make build    # build/ctx for this computer
build/ctx version
```

The tests create their own git repositories and home folders in temporary directories and need only `git` on the PATH.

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

## Licence

[MIT](LICENSE).
The binaries also contain the third-party modules listed in [`licenses.tsv`](licenses.tsv), each under a licence that allows it; every release carries their full texts as `THIRD_PARTY_LICENSES.txt`.
`make licenses-check` fails when a dependency or a licence text changes, until the new text has been read and its line updated.
