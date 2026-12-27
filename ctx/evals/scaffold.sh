#!/usr/bin/env bash
# Fills the empty workspace of an anchor run with a copy of rumbaw/, as a git repository with one commit.
# claude plugin eval starts it with a temporary HOME and none of the shell's variables, so the tree is found
# from this file's own path and git gets its identity here.
set -euo pipefail
cp -R "$(dirname "$0")/rumbaw/." .
git init -q .
git add -A
git -c user.name=rumbaw -c user.email=rumbaw@example.invalid commit -qm "Import rumbaw"
