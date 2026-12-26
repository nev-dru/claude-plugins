#!/usr/bin/env bash
# scripts/pin.sh lets one pull request change the tool and the plugin that runs it (the pin scheme the
# public install asks for): write names this folder's committed source and its build's checksums in the
# plugin's ctx.pin, under the tag release.sh publishes; check fails once the source or the build differs
# from the pin; uncommitted source is never pinned. The build and gh are stand-ins, so this checks what
# pin.sh writes and compares, not the Go build.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$(mktemp -d)"
T="$(cd "$T" && pwd -P)"
trap 'rm -rf "$T"' EXIT
fail() {
  echo "FAIL: $1"
  exit 1
}
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t

REPO="$T/repo"
R="$REPO/tools/ctx"
PIN="$REPO/ctx/bin/ctx.pin"
mkdir -p "$R/scripts" "$REPO/ctx/bin" "$T/bin"
cp "$HERE/pin.sh" "$HERE/tag.sh" "$HERE/release.sh" "$R/scripts/"
printf '#!/usr/bin/env bash\necho notices\n' > "$R/scripts/licenses.sh"
chmod +x "$R/scripts/licenses.sh"
printf 'dist/\n' > "$R/.gitignore"
printf 'package main\n' > "$R/main.go"
# Build stand-in: each binary holds its platform, the source and $TOOLCHAIN, so a change to either changes
# the checksums, as a change to the source or to the Go version does.
cat > "$R/Makefile" << 'MAKE'
dist:
	mkdir dist
	for t in darwin-arm64 darwin-amd64 linux-amd64; do { echo $$t $(TOOLCHAIN); cat main.go; } > dist/ctx-$$t; done
	cd dist && shasum -a 256 ctx-* > SHA256SUMS
MAKE
echo placeholder > "$PIN"
git init -q -b main "$REPO"
git -C "$REPO" add -A
git -C "$REPO" commit -q -m source

# gh stand-in: logs every call and answers that no release exists yet, so release.sh creates one.
export GH_LOG="$T/gh.log"
printf '#!/bin/sh\necho "$*" >> "$GH_LOG"\n[ "$1 $2" != "release view" ]\n' > "$T/bin/gh"
chmod +x "$T/bin/gh"
export PATH="$T/bin:$PATH"

pin() { "$R/scripts/pin.sh" "$@" > "$T/out" 2>&1; }
tag_of_head() { echo "ctx-$(git -C "$REPO" rev-parse HEAD:tools/ctx | cut -c1-12)"; }
# The pin a build of this commit should give, worked out here from the files in dist/.
want_pin() {
  tag_of_head
  for t in darwin-amd64 darwin-arm64 linux-amd64; do
    echo "$(shasum -a 256 "$R/dist/ctx-$t" | awk '{ print $1 }')  ctx-$t"
  done
}

# --- write: the tag of this folder's tree, then the three platforms' checksums, and check agrees
pin write || fail "pin.sh write failed: $(cat "$T/out")"
[ "$(cat "$PIN")" = "$(want_pin)" ] || fail "the pin is not this source's tag and checksums: $(cat "$PIN")"
pin check || fail "check refused the pin just written: $(cat "$T/out")"

# --- the release job publishes under the name the pin holds, so the shim asks for a release that exists
FIRST="$(sed -n 1p "$PIN")"
git -C "$REPO" add -A
git -C "$REPO" commit -q -m pin
: > "$GH_LOG"
"$R/scripts/release.sh" > "$T/out" 2>&1 || fail "release.sh failed: $(cat "$T/out")"
grep -q "^release create $FIRST " "$GH_LOG" || fail "the release is not named as the pin: $FIRST against $(cat "$GH_LOG")"

# --- a change to the tool without a new pin: check fails and says what to run
printf 'package main\n\nfunc main() {}\n' > "$R/main.go"
git -C "$REPO" add -A
git -C "$REPO" commit -q -m "change the tool"
rm -rf "$R/dist"
make -s -C "$R" dist
if pin check; then fail "a pin of the earlier source passed"; fi
grep -q "run make pin in tools/ctx" "$T/out" || fail "stale-pin message: $(cat "$T/out")"

# --- one pull request: the same change writes the pin again, and the pin now names the new source
pin write || fail "pin.sh write failed after a change: $(cat "$T/out")"
[ "$(sed -n 1p "$PIN")" != "$FIRST" ] || fail "the pin kept the earlier source's tag"
[ "$(cat "$PIN")" = "$(want_pin)" ] || fail "the pin is not the changed source's tag and checksums: $(cat "$PIN")"
git -C "$REPO" add -A
git -C "$REPO" commit -q -m "pin the change"
pin check || fail "check refused the new pin once it was committed: $(cat "$T/out")"

# --- a change in the folder that leaves the binaries as they were still moves the tag: check fails until
# the pin names the release this source is published under
echo notes > "$R/NOTES.md"
git -C "$REPO" add -A
git -C "$REPO" commit -q -m notes
rm -rf "$R/dist"
make -s -C "$R" dist
if pin check; then fail "a pin naming the earlier tag passed"; fi
pin write || fail "pin.sh write failed after a change beside the source: $(cat "$T/out")"
git -C "$REPO" add -A
git -C "$REPO" commit -q -m "pin the notes"
pin check || fail "check refused the pin of the new tag: $(cat "$T/out")"

# --- a build that differs from the pin, as another Go version gives: check fails
rm -rf "$R/dist"
make -s -C "$R" dist TOOLCHAIN=other
if pin check; then fail "a build with other checksums passed"; fi

# --- no build to compare with: check says so
rm -rf "$R/dist"
if pin check; then fail "check passed with no build"; fi
grep -q "run make dist first" "$T/out" || fail "no-build message: $(cat "$T/out")"

# --- uncommitted source: never pinned, and the pin stays as it was
BEFORE="$(cat "$PIN")"
echo '// edit' >> "$R/main.go"
if pin write; then fail "uncommitted source was pinned"; fi
[ "$(cat "$PIN")" = "$BEFORE" ] || fail "the pin changed for uncommitted source"

echo "OK pin"
