#!/usr/bin/env bash
# The anchor evals run against the invented repository in evals/rumbaw, and it holds the answers their graders
# expect. Each case's fixture script runs as claude plugin eval runs it: in an empty folder, with an empty HOME
# and none of the shell's variables. The answer to the case's question is then worked out from the files it
# made and held against the pattern in the case's own grader. No model runs here.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; EVALS="$HERE/../evals"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $1"; exit 1; }

# The line a correct run writes to RESULT.md, read from the files in the current folder.
answer() {
  case "$1" in
    anchor-1) for d in packages/*/src/*/; do basename "$d"; done | sort -u | sed 's/^/namespace=/' ;;
    anchor-2) sed -n 's/^requires-python = "\(.*\)"$/python=\1/p' pyproject.toml packages/*/pyproject.toml | sort -u ;;
    anchor-3) sed -n '/^## GitLab CI/,/^## /s/^ *\([A-Z_]*\): .*\.md$/var=\1/p' docs/ci.md ;;
    anchor-4) echo "count=$(ls examples/[0-9][0-9]_*.py | wc -l | tr -d ' ') ex10=$(sed -n '1s/"""//gp' examples/10_*.py)" ;;
    anchor-5) sed -n 's/^| \([0-9]*\) | .*one Claude Code process per `Agent\.session`.*/adr=\1/p' docs/adr/index.md ;;
    *) fail "$1 has no answer here: add how to read it from evals/rumbaw" ;;
  esac
}

for dir in "$EVALS"/anchor-*/; do
  c="$(basename "$dir")"
  mkdir -p "$T/$c/home" "$T/$c/work"
  cd "$T/$c/work"
  env -i PATH="$PATH" HOME="$T/$c/home" bash "$dir/fixture.sh" || fail "$c: the fixture script failed"
  got="$(answer "$c")"
  [ "$(printf '%s\n' "$got" | grep -c .)" = 1 ] || fail "$c: the files give no single answer: $got"
  pattern="$(sed -n "s/^pattern: '\(.*\)'\$/\1/p" "$dir/graders/result.md")"
  [ -n "$pattern" ] || fail "$c: no pattern in graders/result.md"
  # The graders' patterns are JavaScript, whose \" and \b grep -E does not share on every platform.
  printf '%s\n' "$got" | PATTERN="$pattern" perl -ne 'exit !/$ENV{PATTERN}/' || fail "$c: \"$got\" does not match $pattern"
  echo "$c: $got"
done
echo "OK evals"
