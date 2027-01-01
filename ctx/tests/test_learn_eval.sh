#!/usr/bin/env bash
# The learning eval in evals/learn decides whether learned notes help, so its own parts must hold before a session
# is spent on it. Intent: the plan for /ctx:learn asks for an eval on invented projects, with the notes, with a
# plain summary and with neither, decided by a rule fixed before the first run. No model runs here:
#   every task's reference answer counts as solved and finishes its check, and the answer that misses the task's
#     lesson does neither while the project's tests still pass on it
#   a check counts as finished only when it ran, passed last and still passes on the files left behind
#   the rule of evals/learn/RULE.md reads worked tables of wins and losses as it says
#   each turn of a conversation gets the same cap and is entered at its own cost
#   a session works at the root of a repository, so Claude Code lists no skill of a folder above it
#   a session in a scratch home finds the caller's Claude sign-in and nothing else of the caller's keychain, which a
#     stand-in `security` plays here
#   three hand-written notes, put through the real ctx learn commands into a practice hub that another person
#     merges, are what a session on each task's files is then pointed at
# ctx is built from tools/ctx, which needs Go, or is the built binary CTX_BIN names.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
python3 -B "$HERE/../evals/learn/eval.py" selftest --hub
echo "OK learn eval"
