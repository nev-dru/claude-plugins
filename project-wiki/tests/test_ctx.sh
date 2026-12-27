#!/usr/bin/env bash
# The rule: HUB.md is in the format ctx reads, so a wiki can be registered with "ctx hub add". Here the real ctx reads a
# wiki the program made. ctx is built from tools/ctx, which needs Go, or is the built binary CTX_BIN names.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$(mktemp -d)"; T="$(cd "$T" && pwd -P)"
trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $1"; [ -z "${2:-}" ] || printf '%s\n' "$2"; exit 1; }
has() { [[ "$1" == *"$2"* ]] || fail "$3" "$1"; }
hasnt() { [[ "$1" != *"$2"* ]] || fail "$3" "$1"; }

if [ -z "${CTX_BIN:-}" ]; then
  CTX_BIN="$T/ctx-built"
  (cd "$HERE/../../tools/ctx" && go build -o "$CTX_BIN" .) || fail "could not build tools/ctx: install Go, or set CTX_BIN to a built ctx"
fi
wiki() { "$HERE/../bin/project-wiki" "$@"; }
mkdir "$T/home"
ctx() { (cd "$T/home" && HOME="$T/home" GIT_CONFIG_NOSYSTEM=1 "$CTX_BIN" "$@" 2>&1); }

P="$T/wikis/pickup-lockers"
wiki new "$T/wikis" pickup-lockers --title "Pickup lockers" --about "Lockers at two library branches: pickup only" --applies-to 'jira:LOCK-*' > "$T/said"
wiki add "$P" "$HERE/files/rollout.md" "$HERE/files/prd-v1.docx" --origin confluence >> "$T/said"
wiki add "$P" "$HERE/files/prd-v2.docx" --origin confluence --replaces prd >> "$T/said"
cat > "$P/requirements/holding-time.md" <<'PAGE'
---
title: How long an item stays in the locker
date: 2026-03-06
status: active
ids: [REQ-1]
---
Borrowers have three days to come by [[prd#p9]].
PAGE

said="$(ctx hub add "$P")" || fail "ctx hub add refused the wiki" "$said"
has "$said" "added hub pickup-lockers" "ctx did not name the hub"
shown="$(ctx status --json)"
has "$shown" "Lockers at two library branches: pickup only" "ctx did not read the description"
has "$shown" "jira:LOCK-*" "ctx did not read applies_to"
listed="$(ctx hub list | grep '^pickup-lockers ')"
[[ "$listed" == *" hub "*" ok" ]] || fail "ctx did not take HUB.md as it is" "$listed"

found="$(ctx search "three days to come by" --hub pickup-lockers)"
has "$found" "requirements/holding-time.md] How long an item stays in the locker  (requirement" "the search did not find the requirement as a requirement"
found="$(ctx search "supplier opens the test system" --hub pickup-lockers)"
has "$found" "pieces/rollout.md] Rollout plan  (piece" "the search did not find the words of a Markdown source in its pieces"

all="$(ctx list --all --hub pickup-lockers)"
has "$all" "sources/confluence/" "a source's page is not in the index"
hasnt "$all" "/original/" "a saved original is in the index as a note of its own"
hasnt "$all" "pieces/earlier/" "an earlier version is in the index beside the current one"
echo "ok: ctx reads the wiki as a hub"
