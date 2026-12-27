#!/usr/bin/env bash
set -euo pipefail
git clone -q "${RUMBAW_DIR:-$HOME/dev/rumbaw}" . && git checkout -q "$(cat "$(dirname "$0")/../anchor.sha")"
rm -f CLAUDE.md AGENTS.md docs/ctx/INDEX.md   # baseline arm: no L1, no index
