#!/usr/bin/env bash
# Print the release tag of this folder's committed source: ctx- plus the first 12 hex of the folder's git
# tree id. The tag names the source, not the commit that carries it: a pull request can compute it before it
# merges, and a push that leaves this folder unchanged publishes nothing new.
# release.sh publishes under this tag and pin.sh writes it into the plugin, so the plugin's shim asks for
# the name the release job publishes.
set -euo pipefail
cd "$(dirname "$0")/.."

# The tag is read from the commit, so a build of uncommitted files would carry a wrong name.
if [ -n "$(git status --porcelain -- .)" ]; then
  echo "uncommitted changes in $(pwd); commit them first" >&2
  exit 1
fi
prefix="$(git rev-parse --show-prefix)"
tree="$(git rev-parse "HEAD:${prefix%/}")"
echo "ctx-${tree:0:12}"
