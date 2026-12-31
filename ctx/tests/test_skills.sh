#!/usr/bin/env bash
# The skills carry the hub routing flow: the promote skill files hub rows through ctx place and ctx-promote with the
# reply grammar, never skips a row silently and asks before pushing; the search skill narrows with --hub; intake has
# row 5a; the hub skill names the before-sharing default; the learn skill routes each lesson with intake.md before
# it joins the promote skill's list, so a lesson whose home is no hub is named and not filed. (The plugin test kit
# cannot read files, so this is bash.)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; S="$HERE/../skills"
fail() { echo "FAIL: $1"; exit 1; }
for s in 'ctx place signals' 'ctx place apply' 'ctx-promote start <hub>' 'ctx-promote commit <hub>' '`go`' '`yes N`' \
  'Never skip a row silently' '`push <hub> (<n> notes)?`' '`allow N <reason>`' '`redact N`' '`show N`' '`N → hub`'; do
  grep -qF -- "$s" "$S/promote/SKILL.md" || fail "promote skill lacks: $s"
done
if grep -q 'disable-model-invocation' "$S/promote/SKILL.md"; then fail "the model must be able to open the promote skill"; fi
grep -qF 'clearly about one hub' "$S/search/SKILL.md" || fail "search skill lacks the --hub rule"
grep -qF '| 5a |' "$S/promote/intake.md" || fail "intake lacks row 5a"
grep -qF 'before-sharing' "$S/hub/SKILL.md" || fail "hub skill lacks the before-sharing default"
L="$S/learn/SKILL.md"
grep -qF 'Not for a hub: <title> → ' "$L" || fail "learn skill lacks the line that names a home other than a hub"
routed="$(grep -nF '`../promote/intake.md`' "$L" | head -1 | cut -d: -f1 || true)"
listed="$(grep -nF 'hub step from 5b to 5f' "$L" | head -1 | cut -d: -f1 || true)"
[ -n "$routed" ] && [ -n "$listed" ] && [ "$routed" -lt "$listed" ] || fail "learn skill does not route a lesson with the intake guide before the list"
[ -f "$S/learn/../promote/intake.md" ] || fail "the intake guide is not where the learn skill reads it"
echo "OK skills"
