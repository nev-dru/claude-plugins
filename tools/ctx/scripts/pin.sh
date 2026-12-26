#!/usr/bin/env bash
# The plugin's shim (../../ctx/bin/ctx) runs the build that ../../ctx/bin/ctx.pin names: the release tag of
# this folder's source on the first line, then the checksum of each platform's binary.
#   pin.sh write   build dist/ and write the pin for this folder's committed source
#   pin.sh check   fail unless the pin names this folder's committed source and dist/'s checksums
# The tag is known before a change merges (scripts/tag.sh) and the builds give the same checksums on any
# computer (Makefile, dist), so one pull request changes the tool and the plugin that runs it. CI runs
# check on every change, which keeps the plugin on the build of the source beside it.
set -euo pipefail
cd "$(dirname "$0")/.."
pin=../../ctx/bin/ctx.pin

tag="$(scripts/tag.sh)"
case "${1:-}" in
  write)
    rm -rf dist
    make dist
    {
      echo "$tag"
      cat dist/SHA256SUMS
    } > "$pin"
    echo "pinned $tag in ctx/bin/ctx.pin; commit that file with this change"
    ;;
  check)
    if [ ! -f dist/SHA256SUMS ]; then
      echo "pin: no dist/SHA256SUMS to compare with; run make dist first" >&2
      exit 1
    fi
    if ! diff <(echo "$tag" && cat dist/SHA256SUMS) "$pin" >&2; then
      echo "pin: ctx/bin/ctx.pin does not name this source's build (< this source, > the pin)." >&2
      echo "pin: run make pin in tools/ctx and commit ctx/bin/ctx.pin." >&2
      exit 1
    fi
    echo "ctx/bin/ctx.pin names $tag and its checksums"
    ;;
  *)
    echo "usage: scripts/pin.sh write|check" >&2
    exit 2
    ;;
esac
