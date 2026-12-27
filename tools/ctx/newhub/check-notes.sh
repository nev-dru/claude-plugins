#!/bin/sh
# Checks every commit after the one $1 names for text that must stay out of a shared hub: secrets, characters nobody
# can see, and paths of one person's own folder. Without a commit it knows, it checks them all.
# It downloads the ctx build named here and runs it only when it matches the checksum below. For a newer build, copy
# the tag and the checksums from bin/ctx.pin of a newer ctx plugin.
# CTX_DOWNLOAD_BASE names another host that serves the same files, as <base>/<tag>/<file>.
set -eu
tag=@TAG@
checksums='
@CHECKSUMS@
'
os="$(uname -s | tr '[:upper:]' '[:lower:]')"
arch="$(uname -m)"
case "$arch" in x86_64) arch=amd64 ;; aarch64) arch=arm64 ;; esac
file="ctx-$os-$arch"
want="$(printf '%s\n' "$checksums" | awk -v f="$file" '$2 == f { print $1 }')"
if [ -z "$want" ]; then
  echo "check-notes: there is no ctx build for $os $arch" >&2
  exit 2
fi
base="${CTX_DOWNLOAD_BASE:-https://github.com/nev-dru/claude-plugins/releases/download}"
dir="$(mktemp -d)"
trap 'rm -rf "$dir"' EXIT
if ! curl --fail --silent --show-error --location --retry 3 --proto '=https,http,file' --proto-redir '=https,http' \
  --connect-timeout 20 --max-time 600 --output "$dir/ctx" "${base%/}/$tag/$file"; then
  echo "check-notes: could not download $file of $tag" >&2
  exit 2
fi
if command -v sha256sum > /dev/null 2>&1; then got="$(sha256sum "$dir/ctx")"; else got="$(shasum -a 256 "$dir/ctx")"; fi
if [ "${got%% *}" != "$want" ]; then
  echo "check-notes: $file of $tag does not match its checksum, so it was not run" >&2
  exit 2
fi
chmod +x "$dir/ctx"
# A host may check the repository out as another user than the one this runs as, and git then refuses to read it.
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0='*'
"$dir/ctx" scan --range "$(dirname "$0")" --since "${1:-}"
