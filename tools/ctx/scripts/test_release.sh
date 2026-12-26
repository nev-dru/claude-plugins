#!/usr/bin/env bash
# scripts/release.sh publishes the three platforms with SHA256SUMS as release assets (the release job's whole
# purpose): the tag names this folder's tree, a published release that holds every file is left alone, one
# missing files gets only those, a draft left by a stopped run is removed and published anew, and uncommitted
# source is refused. gh and the build are stand-ins, so this checks what release.sh asks of them, not GitHub
# itself.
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
mkdir -p "$R/scripts" "$T/bin"
cp "$HERE/release.sh" "$HERE/tag.sh" "$R/scripts/"
printf '#!/usr/bin/env bash\necho notices\n' > "$R/scripts/licenses.sh"
chmod +x "$R/scripts/licenses.sh"
printf 'dist/\n' > "$R/.gitignore"
printf 'package main\n' > "$R/main.go"
cat > "$R/Makefile" << 'EOF'
dist:
	mkdir dist
	for t in darwin-arm64 darwin-amd64 linux-amd64; do echo $$t > dist/ctx-$$t; done
	cd dist && shasum -a 256 ctx-* > SHA256SUMS
EOF
git init -q -b main "$REPO"
git -C "$REPO" add -A
git -C "$REPO" commit -q -m source

# gh stand-in: logs every call; `release view` prints $GH_RELEASE, which holds what gh answers to the view
# release.sh asks for ("published" or "draft", then one file name per line), or fails when there is no such
# file, as gh does for a release that does not exist. `release delete` removes it, as deleting a release does.
export GH_LOG="$T/gh.log" GH_RELEASE="$T/release"
cat > "$T/bin/gh" << 'EOF'
#!/usr/bin/env bash
echo "$*" >> "$GH_LOG"
case "$1 $2" in
  "release view")
    [ -f "$GH_RELEASE" ] || exit 1
    cat "$GH_RELEASE"
    ;;
  "release delete") rm -f "$GH_RELEASE" ;;
esac
EOF
chmod +x "$T/bin/gh"
export PATH="$T/bin:$PATH"

release() {
  : > "$GH_LOG"
  rm -rf "$R/dist"
  "$R/scripts/release.sh" > "$T/out" 2>&1
}
calls() { grep -c "^release $1 " "$GH_LOG" || true; }
tag_of_head() { echo "ctx-$(git -C "$REPO" rev-parse HEAD:tools/ctx | cut -c1-12)"; }

# --- no release yet: one create, tagged by the folder's tree, at this commit, with the five files
TAG="$(tag_of_head)"
HEAD_SHA="$(git -C "$REPO" rev-parse HEAD)"
release || fail "release.sh failed with no release: $(cat "$T/out")"
want="release create $TAG dist/ctx-darwin-arm64 dist/ctx-darwin-amd64 dist/ctx-linux-amd64 dist/SHA256SUMS dist/THIRD_PARTY_LICENSES.txt --target $HEAD_SHA "
grep -qF -- "$want" "$GH_LOG" || fail "create call: $(cat "$GH_LOG")"
grep -q -- "^release create .* --latest$" "$GH_LOG" || fail "the release is not marked latest: $(cat "$GH_LOG")"
[ "$(calls upload)" = 0 ] || fail "an upload beside the create"
(cd "$R/dist" && shasum -a 256 -c SHA256SUMS > /dev/null) || fail "SHA256SUMS does not verify the built files"
[ "$(wc -l < "$R/dist/SHA256SUMS" | tr -d ' ')" = 3 ] || fail "SHA256SUMS does not list exactly the three platforms"

# --- the published release holds every file: nothing is built and nothing is written
printf 'published\nctx-darwin-arm64\nctx-darwin-amd64\nctx-linux-amd64\nSHA256SUMS\nTHIRD_PARTY_LICENSES.txt\n' > "$GH_RELEASE"
release || fail "release.sh failed on a complete release"
[ "$(calls create)" = 0 ] && [ "$(calls upload)" = 0 ] && [ "$(calls delete)" = 0 ] || fail "a complete release was written to: $(cat "$GH_LOG")"
[ ! -e "$R/dist" ] || fail "a complete release was rebuilt"

# --- a published release missing files: only those go up, and nothing published is replaced or removed
printf 'published\nctx-darwin-arm64\nSHA256SUMS\n' > "$GH_RELEASE"
release || fail "release.sh failed on a partial release"
grep -qxF -- "release upload $TAG dist/ctx-darwin-amd64 dist/ctx-linux-amd64 dist/THIRD_PARTY_LICENSES.txt" "$GH_LOG" || fail "upload call: $(cat "$GH_LOG")"
[ "$(calls create)" = 0 ] && [ "$(calls delete)" = 0 ] || fail "a published release was created again or removed: $(cat "$GH_LOG")"
if grep -q -- "--clobber" "$GH_LOG"; then fail "published files were replaced"; fi

# --- a draft a stopped run left, even one listing every file: removed first, then published whole by one create
printf 'draft\nctx-darwin-arm64\nctx-darwin-amd64\nctx-linux-amd64\nSHA256SUMS\nTHIRD_PARTY_LICENSES.txt\n' > "$GH_RELEASE"
release || fail "release.sh failed on a leftover draft: $(cat "$T/out")"
[ "$(sed -n 2p "$GH_LOG")" = "release delete $TAG --yes" ] || fail "the draft was not removed first: $(cat "$GH_LOG")"
grep -qF -- "$want" "$GH_LOG" || fail "the draft was not published anew by a create: $(cat "$GH_LOG")"
[ "$(calls upload)" = 0 ] || fail "files were added to a draft that nothing publishes"

# --- a commit outside the folder keeps the tag; a commit inside it changes the tag
echo x > "$REPO/elsewhere.txt"
git -C "$REPO" add -A
git -C "$REPO" commit -q -m elsewhere
release || fail "release.sh failed after a commit outside the folder"
grep -q "^release view $TAG " "$GH_LOG" || fail "a commit outside the folder changed the tag: $(cat "$GH_LOG")"
printf 'package main\n\nfunc main() {}\n' > "$R/main.go"
git -C "$REPO" add -A
git -C "$REPO" commit -q -m change
[ "$(tag_of_head)" != "$TAG" ] || fail "the folder's tree did not change"
release || fail "release.sh failed after a commit inside the folder"
grep -q "^release view $(tag_of_head) " "$GH_LOG" || fail "a commit inside the folder kept the old tag: $(cat "$GH_LOG")"

# --- uncommitted source: refused before gh is asked anything
echo '// edit' >> "$R/main.go"
if release; then fail "uncommitted source was released"; fi
[ ! -s "$GH_LOG" ] || fail "gh was called for uncommitted source: $(cat "$GH_LOG")"

echo "OK release"
