#!/usr/bin/env bash
# bin/ctx runs for a person who never had access to the owner's repositories (the ask behind the public
# install): it fetches <base>/<tag>/<file> with curl alone, with no gh and no token; it installs a file only
# when it matches the checksum this plugin carries in ctx.pin; and CTX_DOWNLOAD_BASE names another host, such
# as a team's own. The builds, uname and the default host's curl are stand-ins, so this checks what the shim
# asks for and what it installs, not the release host.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$(mktemp -d)"
T="$(cd "$T" && pwd -P)"
trap 'rm -rf "$T"' EXIT
fail() {
  echo "FAIL: $1"
  exit 1
}
sum() { if command -v sha256sum > /dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | awk '{ print $1 }'; }

TAG=ctx-0123456789ab
mkdir -p "$T/plugin/bin" "$T/bin" "$T/fakecurl" "$T/builds/$TAG" "$T/tampered/$TAG" "$T/empty"
cp "$HERE/../bin/ctx" "$T/plugin/bin/ctx"
SHIM="$T/plugin/bin/ctx"

# Stand-in builds: each prints its platform and arguments, and exits 7 when asked to.
for p in linux-amd64 darwin-arm64; do
  printf '#!/bin/sh\necho "%s build: $*"\n[ "$1" != boom ] || exit 7\n' "$p" > "$T/builds/$TAG/ctx-$p"
done
printf '#!/bin/sh\necho "not the pinned build"\n' > "$T/tampered/$TAG/ctx-linux-amd64"
{
  echo "$TAG"
  for p in darwin-arm64 linux-amd64; do echo "$(sum "$T/builds/$TAG/ctx-$p")  ctx-$p"; done
} > "$T/plugin/bin/ctx.pin"

# uname stand-in: the platform comes from UNAME_S and UNAME_M, so the same cases run on any computer.
printf '#!/bin/sh\ncase "$1" in -s) echo "$UNAME_S";; -m) echo "$UNAME_M";; esac\n' > "$T/bin/uname"
# gh stand-in: logs every call; the shim must make none.
printf '#!/bin/sh\necho "$*" >> "%s/gh.log"\n' "$T" > "$T/bin/gh"
# curl stand-in, on the PATH only where the address is not a local folder: logs its arguments, then answers
# like curl --fail does: the file the address's last two parts name (<tag>/<file>) out of $BUILDS, or status
# 22 with curl's own words when the host has no such file.
cat > "$T/fakecurl/curl" << 'EOF'
#!/usr/bin/env bash
echo "$*" >> "$CURL_LOG"
out=""
url=""
while [ $# -gt 0 ]; do
  case "$1" in
    --output) out="$2"; shift ;;
    --proto | --proto-redir | --connect-timeout | --max-time) shift ;;
    -*) ;;
    *) url="$1" ;;
  esac
  shift
done
file="${url##*/}"
rest="${url%/*}"
if [ ! -f "$BUILDS/${rest##*/}/$file" ]; then
  echo "curl: (22) The requested URL returned error: 404" >&2
  exit 22
fi
cp "$BUILDS/${rest##*/}/$file" "$out"
EOF
chmod +x "$T/bin/uname" "$T/bin/gh" "$T/fakecurl/curl" "$T"/builds/"$TAG"/* "$T"/tampered/"$TAG"/*
export CURL_LOG="$T/curl.log" BUILDS="$T/builds"
REAL_PATH="$T/bin:$PATH"
FAKE_PATH="$T/fakecurl:$T/bin:$PATH"

# shim <home> <path> <uname -s> <uname -m> [args]: run the shim; its output lands in $T/out and $T/err.
shim() {
  local home="$T/$1" path="$2" s="$3" m="$4"
  shift 4
  mkdir -p "$home"
  HOME="$home" PATH="$path" UNAME_S="$s" UNAME_M="$m" "$SHIM" "$@" > "$T/out" 2> "$T/err"
}
installed() { ls -A "$T/$1/.config/ctx/bin" 2> /dev/null | tr '\n' ' '; }

# --- no other host named: the public release's address, curl alone, no token, and the pinned file installed
: > "$CURL_LOG"
GH_TOKEN=tok-marker GITHUB_TOKEN=tok-marker shim home1 "$FAKE_PATH" Linux x86_64 search widgets || fail "first run failed: $(cat "$T/err")"
[ "$(cat "$T/out")" = "linux-amd64 build: search widgets" ] || fail "the build did not run with the arguments: $(cat "$T/out")"
[ "$(awk '{ print $NF }' "$CURL_LOG")" = "https://github.com/nev-dru/claude-plugins/releases/download/ctx-0123456789ab/ctx-linux-amd64" ] || fail "download address: $(cat "$CURL_LOG")"
if grep -q tok-marker "$CURL_LOG"; then fail "a token from the environment was sent: $(cat "$CURL_LOG")"; fi
[ ! -e "$T/gh.log" ] || fail "gh was called: $(cat "$T/gh.log")"
[ "$(installed home1)" = "$TAG " ] || fail "installed files: $(installed home1)"
[ "$(sum "$T/home1/.config/ctx/bin/$TAG")" = "$(sum "$T/builds/$TAG/ctx-linux-amd64")" ] || fail "the installed file is not the pinned build"

# --- an installed build runs without a download, and its exit status is the shim's
status=0
shim home1 "$FAKE_PATH" Linux x86_64 boom || status=$?
[ "$status" = 7 ] || fail "exit status $status, want the build's 7"
[ "$(wc -l < "$CURL_LOG" | tr -d ' ')" = 1 ] || fail "an installed build was downloaded again: $(cat "$CURL_LOG")"

# --- another host, named with a trailing slash: fetched from <base>/<tag>/<file> by the real curl
CTX_DOWNLOAD_BASE="file://$T/builds/" shim home2 "$REAL_PATH" Darwin arm64 version || fail "download from another base failed: $(cat "$T/err")"
[ "$(cat "$T/out")" = "darwin-arm64 build: version" ] || fail "the build from another base did not run: $(cat "$T/out")"

# --- a host serving other bytes under the pinned name: refused, never run, nothing left behind
if CTX_DOWNLOAD_BASE="file://$T/tampered" shim home3 "$REAL_PATH" Linux x86_64 version; then fail "a file that is not the pinned build was accepted"; fi
grep -q "does not match the checksum this plugin carries" "$T/err" || fail "mismatch message: $(cat "$T/err")"
[ ! -s "$T/out" ] || fail "the unpinned file ran: $(cat "$T/out")"
[ -z "$(installed home3)" ] || fail "a refused download left files: $(installed home3)"

# --- a host without the file: the message names the build and the host, and nothing is installed
if CTX_DOWNLOAD_BASE="file://$T/empty" shim home4 "$REAL_PATH" Linux x86_64 version; then fail "a missing file was accepted"; fi
grep -q "could not download ctx-linux-amd64 of $TAG from file://$T/empty" "$T/err" || fail "missing-file message: $(cat "$T/err")"
[ -z "$(installed home4)" ] || fail "a failed download left files: $(installed home4)"

# --- a base carrying a sign-in: curl gets it whole, the message leaves it out
: > "$CURL_LOG"
if BUILDS="$T/empty" CTX_DOWNLOAD_BASE="https://deploy:s3cret@mirror.example/ctx" shim home5 "$FAKE_PATH" Linux x86_64 version; then fail "a host answering 404 was accepted"; fi
[ "$(awk '{ print $NF }' "$CURL_LOG")" = "https://deploy:s3cret@mirror.example/ctx/$TAG/ctx-linux-amd64" ] || fail "download address with a sign-in: $(cat "$CURL_LOG")"
grep -q "from https://mirror.example/ctx" "$T/err" || fail "the message does not name the host: $(cat "$T/err")"
if grep -q "s3cret" "$T/err"; then fail "the message shows the sign-in: $(cat "$T/err")"; fi

# --- a platform the pin has no line for: said so, with no download attempted
: > "$CURL_LOG"
if shim home6 "$FAKE_PATH" Linux aarch64 version; then fail "a platform without a pinned build ran"; fi
grep -q "no build for linux arm64" "$T/err" || fail "unsupported-platform message: $(cat "$T/err")"
[ ! -s "$CURL_LOG" ] || fail "a download was attempted for a platform without a pin: $(cat "$CURL_LOG")"

echo "OK shim"
