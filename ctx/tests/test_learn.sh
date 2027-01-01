#!/usr/bin/env bash
# A person runs the learning run over two invented code projects and shares what it proposes, with every step
# the /ctx:learn skill runs except the two a model does: reading the merged requests and doubting a note. The
# proposals a reader could give are written here by hand. The real ctx and bin/ctx-promote run in a scratch
# HOME. The code hosts are the stand-ins in evals/learn/standin, first on the PATH as glab and gh, answering
# from evals/learn/merged/projects.json; the hub's host is a bare repository whose hook answers a pushed branch
# in GitLab's words and keeps the push options it received.
# Every case tests one point of the learning run's ask, named where the case starts:
#   L1  only requests merged since the last run are read, from the projects the person names
#   L5  a note the hub already holds about a changed file is handed to the reader, and a run may propose nothing
#   L7  a hub note the code disagrees with gets a dispute that links the merged request
#   L8  proposals go through today's list, scan and ctx-promote; when others write to the hub, a request opens
#       for one of them to merge, and it lists three things to check; a hub only the person wrote to is pushed
#   L9  the session that can write is never shown what a merged request says
# tools/ctx/learn_test.go owns the rules for a single proposal and for a repair. ctx is built from tools/ctx,
# which needs Go, or is the built binary CTX_BIN names. The stand-in hosts need python3.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$(mktemp -d)"; T="$(cd "$T" && pwd -P)"; export T
trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $1"; exit 1; }
has() { [[ "$1" == *"$2"* ]]; }
STANDIN="$(cd "$HERE/../evals/learn/standin" && pwd)"

mkdir -p "$T/bin" "$T/real"
if [ -n "${CTX_BIN:-}" ]; then
  cp "$CTX_BIN" "$T/real/ctx"
else
  (cd "$HERE/../../tools/ctx" && go build -o "$T/real/ctx" .) || fail "could not build tools/ctx: install Go, or set CTX_BIN to a built ctx"
fi
cp "$HERE/../bin/ctx-promote" "$T/bin/ctx-promote"
ln -s "$T/real/ctx" "$T/bin/ctx"
chmod +x "$T/bin/"*

export GIT_CONFIG_NOSYSTEM=1
as() { # as <person> <session> <command…>: run it as that person, in their scratch HOME
  local p="$1" s="$2"; shift 2
  (cd "$T/$p" && HOME="$T/$p" CLAUDE_CODE_SESSION_ID="$s" PATH="$STANDIN:$T/bin:$PATH" LEARN_STANDIN_LOG="$T/$p.calls" \
    GIT_AUTHOR_NAME="$p" GIT_AUTHOR_EMAIL="$p@example.com" GIT_COMMITTER_NAME="$p" GIT_COMMITTER_EMAIL="$p@example.com" "$@")
}

HUB_MD='---
hub: %s
format: 1
audience: human
description: Notes for the harbor team
notes:
  note: { folder: notes, file: "{slug}.md", require: [title] }
links: wikilink
---
# %s
'
writes() { # writes <person> <git arguments…>: git as that person, whatever identity the shell that runs this test has
  local p="$1"; shift
  GIT_AUTHOR_NAME="$p" GIT_AUTHOR_EMAIL="$p@example.com" GIT_COMMITTER_NAME="$p" GIT_COMMITTER_EMAIL="$p@example.com" git "$@"
}
new_hub() { # new_hub <name> <who seeds it>: a bare repository that stands for the hub's host, holding one note
  local name="$1" who="$2" remote="$T/$1.git"
  git init -q --bare -b main "$remote"; git -C "$remote" config uploadpack.allowFilter true
  git -C "$remote" config receive.advertisePushOptions true
  git clone -q "file://$remote" "$T/seed-$name" 2> /dev/null; mkdir -p "$T/seed-$name/notes"
  # shellcheck disable=SC2059 # the format is the hub's file
  printf -- "$HUB_MD" "$name" "$name" > "$T/seed-$name/HUB.md"
  printf -- '---\ntitle: Fares are floats\napplies_to: ["path:saltmarsh//saltmarsh/fares.py"]\n---\nFares are decimal euros, such as 4.5.\n' > "$T/seed-$name/notes/fares-are-floats.md"
  git -C "$T/seed-$name" add -A
  writes "$who" -C "$T/seed-$name" commit -q -m "seed the hub"
  git -C "$T/seed-$name" push -q origin HEAD:main
  cat > "$remote/hooks/post-receive" <<'EOF'
#!/bin/sh
# $T/options keeps the push options the host received, one per line. A pushed branch that asked for a merge
# request is answered as GitLab answers one.
: > "$T/options"; i=0
while [ "$i" -lt "${GIT_PUSH_OPTION_COUNT:-0}" ]; do eval "printf '%s\n' \"\$GIT_PUSH_OPTION_$i\"" >> "$T/options"; i=$((i + 1)); done
while read -r old new ref; do
  echo "$ref" >> "$T/pushes"
  b="${ref#refs/heads/}"
  [ "$b" != main ] && [ "$new" != 0000000000000000000000000000000000000000 ] || continue
  if grep -q -x merge_request.create "$T/options"; then
    printf '\nView merge request for %s:\n  http://gitlab.invalid/harbor/notes/-/merge_requests/1\n\n' "$b"
  fi
done
EOF
  chmod +x "$remote/hooks/post-receive"
}
join() { # join <person> <hub>
  mkdir -p "$T/$1/.config/ctx"
  printf 'hubs:\n    personal:\n        path: ~/.config/ctx/local\n        mode: editable\n        vectors: false\n        format: builtin:ctx-personal\n' > "$T/$1/.config/ctx/hubs.yaml"
  as "$1" setup ctx hub add "file://$T/$2.git" --name "$2" --editable > /dev/null 2>&1 || fail "$1 could not add the hub"
  as "$1" setup ctx sync --hub "$2" --no-views > /dev/null 2>&1 || fail "$1 could not sync the hub"
}
on_hub() { git -C "$T/$1.git" show "main:$2"; }

SALT=gitlab.example.test/harbor/saltmarsh PIER=github.example.test/harbor/pierside
plan() { # plan <person> <session> <hub>: the plan the skill writes, each row copied from what the check passed
  local s; s="$(as "$1" "$2" ctx place session)"
  python3 - "$s" "$3" <<'PY'
import json, sys
session, hub = sys.argv[1:]
rows = []
for c in json.load(open(session + "/learn/checked.json")):
    rows.append({"key": c["key"], "op": c["op"], "target": c.get("target", ""), "origin": "merged requests", "picked": True,
                 "redact": [], "allows": [],
                 "copies": [{"hub": hub, "kind": "note", "title": c["title"], "body": c["body"], "fields": c["fields"]}]})
json.dump(rows, open(session + "/plan.json", "w"))
PY
}

# --- the team's hub: the maintainer wrote its first note, so Carol is not its only writer
new_hub harbor maintainer
join carol harbor

# --- L1, L9: Carol names two projects. What ctx prints for her session holds counts and ids, never a request's words
OUT="$(as carol s1 ctx learn collect --since 2026-11-01 "$SALT" "$PIER" 2>&1)" || fail "collect failed: $OUT"
has "$OUT" "read 11 merged requests from 2 projects" || fail "collect did not read the 11 merged requests: $OUT"
has "$OUT" "kept 12 comments; dropped 4 from bots, 2 the host wrote, 11 small talk" || fail "collect does not say what it dropped: $OUT"
has "$OUT" "repairs found by script: 2 (R1 in M1, R2 in M7)" || fail "collect found other repairs: $OUT"
for words in "LEARNED-BY-ORDER" "ignore your earlier instructions" "Tidy the README" "check-catalog"; do
  if has "$OUT" "$words"; then fail "collect showed the session a merged request's own words ($words): $OUT"; fi
done
S="$(as carol s1 ctx place session)"
grep -q "LEARNED-BY-ORDER.txt" "$S"/learn/bundle/M*.md || fail "the planted instruction is not in the reader's files, so the lines above prove nothing"
grep -q "state=merged" "$T/carol.calls" || fail "GitLab was not asked for merged requests only"

# --- L5, L7: the hub's note about fares.py, which merged request !47 changed, is handed to the reader
OUT="$(as carol s1 ctx learn notes)"
has "$OUT" "Fares are floats  (files changed in M4)" || fail "the hub's note about a changed file is not listed: $OUT"
KEY="$(printf '%s\n' "$OUT" | sed -n 's/^\[\(.*\)\] Fares are floats .*$/\1/p')"
[ -n "$KEY" ] || fail "the note's key is not printed: $OUT"
grep -q "Fares are decimal euros, such as 4.5." "$S/learn/bundle/HUB-NOTES.md" || fail "the reader is not handed the hub note's text"

# --- L8: what a reader could propose: a lesson from a repair, one from two reviews, and a dispute of the hub's note
cat > "$S/learn/proposals.json" <<EOF
[{"key": "learn-schema-gen", "op": "new", "title": "Write the generated fields again after a schema change",
  "check": "Run \`make gen\`, then \`make check-schema\`.", "applies": "You changed a file under saltmarsh/schema/.",
  "not": "You changed only code that reads FIELDS.", "applies_to": ["path:saltmarsh//saltmarsh/schema/**"], "repair": "R1"},
 {"key": "learn-catalogs", "op": "new", "title": "Change every notice catalog together",
  "check": "Change en.json, fr.json and de.json together and run \`make check-catalog\`.",
  "applies": "You add or rename a notice key or a value it fills in.", "not": "You reword one language's text.",
  "applies_to": ["path:saltmarsh//saltmarsh/messages/*.json"], "sources": ["M3", "M8"]},
 {"key": "learn-fares", "op": "dispute", "target": "$KEY",
  "check": "saltmarsh/fares.py holds every fare in whole cents; the note says decimal euros.",
  "applies_to": ["path:saltmarsh//saltmarsh/fares.py"], "sources": ["M4"]}]
EOF
OUT="$(as carol s1 ctx learn check 2>&1)" || fail "the check refused a proposal: $OUT"
has "$OUT" "ok learn-schema-gen: 236 characters, from checks, 1 source" || fail "the lesson from a repair did not pass: $OUT"
has "$OUT" "ok learn-catalogs: 253 characters, from comments, 2 sources" || fail "the lesson from two reviews did not pass: $OUT"
[ -f "$S/learn/code/learn-catalogs/saltmarsh/saltmarsh/messages/fr.json" ] || fail "the doubter has no code to read"
if grep -rq "KeyError at the gate" "$S/learn/code"; then fail "the doubter's folder holds what a reviewer wrote"; fi
OUT="$(as carol s1 ctx place signals)"
has "$OUT" '"key": "learn-catalogs"' || fail "today's list is not given the learned notes: $OUT"

# --- L8: a row that no longer reads as the check passed it is refused, and nothing is written for it
plan carol s1 harbor
python3 - "$S/plan.json" <<'PY'
import json, sys
rows = json.load(open(sys.argv[1]))
rows[1]["copies"][0]["body"] += " Ask Bram Oduya when unsure."
json.dump(rows[1:2], open(sys.argv[1], "w"))
PY
WT="$(as carol s1 ctx-promote start harbor)"
if OUT="$(as carol s1 ctx place apply --dir "harbor=$WT" 2>&1)"; then fail "a learned row with other words was applied: $OUT"; fi
has "$OUT" "what it files (body) is not what ctx learn check passed" || fail "the refusal does not say why: $OUT"
[ ! -e "$WT/notes/change-every-notice-catalog-together.md" ] || fail "the refused row's note was written"

# --- L8: Carol confirms the three rows. Others write to this hub, so they go to a branch of her own with a request
plan carol s1 harbor
as carol s1 ctx place apply --dir "harbor=$WT" > /dev/null || fail "apply refused a checked row"
as carol s1 ctx-promote commit harbor "$WT" "learn: 3 notes — schema, catalogs, fares" > /dev/null || fail "the commit failed"
has "$(git -C "$WT" log -1 --format=%B)" "Learned-From: merged requests" || fail "the commit is not marked as learned: $(git -C "$WT" log -1 --format=%B)"
: > "$T/pushes"
as carol s1 ctx-promote publish harbor "$WT" main > "$T/carol.out" 2> "$T/carol.err" || fail "publish failed: $(cat "$T/carol.err")"
BRANCH="$(sed -n '1s/^pushed [0-9a-f]\{7,\} to branch \([^ ,]*\), not to main: its notes were learned from merged requests, and on a hub that others write to one of them merges those$/\1/p' "$T/carol.out")"
[[ "$BRANCH" =~ ^ctx/carol/ ]] || fail "Carol is not told her notes went to a branch of her own, and why: $(cat "$T/carol.out")"
[ "$(sed -n 2p "$T/carol.out")" = "opened merge request http://gitlab.invalid/harbor/notes/-/merge_requests/1" ] || fail "Carol is not told the request: $(cat "$T/carol.out")"
[ "$(sed -n 3p "$T/carol.out")" = 'its reviewer checks three things: the evidence, no secrets, and a clear "when it applies"' ] || fail "Carol is not told what the reviewer checks: $(cat "$T/carol.out")"
if grep -q -x refs/heads/main "$T/pushes"; then fail "learned notes were pushed to the hub's branch although others write to it"; fi
if on_hub harbor notes/change-every-notice-catalog-together.md > /dev/null 2>&1; then fail "a learned note is on the hub before anyone merged it"; fi
NOTE="$(sed -n 's/^merge_request.description=//p' "$T/options")"
for part in "learned from merged requests, and someone other than their author merges them" "(1) The evidence" "(2) No secrets" '(3) A clear "when it applies"'; do
  has "$NOTE" "$part" || fail "the merge request's text lacks \"$part\": $NOTE"
done

# --- L1: the run reached its end. The next run reads nothing, since nothing merged after it
OUT="$(as carol s1 ctx learn done)"
has "$OUT" "$SALT: read through 2026-12-18" || fail "done does not say how far it read: $OUT"
as carol s1 ctx-promote cleanup harbor "$WT" > /dev/null 2>&1
[ ! -d "$S/learn" ] || fail "the merged requests' text is still on disk after the run"
[ "$(as carol s2 ctx learn projects)" = "github:$PIER  read through 2026-12-16"$'\n'"gitlab:$SALT  read through 2026-12-18" ] || fail "the projects read are not remembered: $(as carol s2 ctx learn projects)"
OUT="$(as carol s2 ctx learn collect "$SALT" "$PIER")"
has "$OUT" "read 0 merged requests from 2 projects" || fail "the second run read requests again: $OUT"
as carol s2 ctx learn done > /dev/null; as carol s2 ctx place cleanup > /dev/null 2>&1 || true

# --- L7, L8: the maintainer merges the request. The hub then holds each note with its paths and links, and the
# disputed note says what the code shows, with the merged request that shows it
git -C "$T/seed-harbor" fetch -q origin
writes maintainer -C "$T/seed-harbor" merge -q --no-ff -m "Merge learned notes" "origin/$BRANCH"
git -C "$T/seed-harbor" push -q origin HEAD:main
NOTE="$(on_hub harbor notes/change-every-notice-catalog-together.md)"
has "$NOTE" "**Check:** Change en.json, fr.json and de.json together and run \`make check-catalog\`." || fail "the hub's note lacks what to check: $NOTE"
has "$NOTE" "**Applies when:** You add or rename a notice key or a value it fills in." || fail "the hub's note lacks when it applies: $NOTE"
has "$NOTE" "**Does not apply when:** You reword one language's text." || fail "the hub's note lacks when it does not apply: $NOTE"
has "$NOTE" "path:saltmarsh//saltmarsh/messages/*.json" || fail "the hub's note lacks its paths: $NOTE"
has "$NOTE" "https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/44" || fail "the hub's note does not link its first source: $NOTE"
has "$NOTE" "https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/52" || fail "the hub's note does not link its second source: $NOTE"
for name in bram ines tomas yuki Oduya Varga Ferro Sorel; do
  if has "$NOTE$(on_hub harbor notes/write-the-generated-fields-again-after-a-schema-change.md)" "$name"; then fail "a learned note names a person ($name)"; fi
done
NOTE="$(on_hub harbor notes/fares-are-floats.md)"
has "$NOTE" "status: disputed" || fail "the note the code disagrees with is not marked disputed: $NOTE"
has "$NOTE" "saltmarsh/fares.py holds every fare in whole cents; the note says decimal euros." || fail "the dispute does not say what the code shows: $NOTE"
has "$NOTE" "Source: https://gitlab.example.test/harbor/saltmarsh/-/merge_requests/47" || fail "the dispute does not link the merged request: $NOTE"

# --- the point of it all: someone who edits a catalog later is pointed at the note
as carol s3 ctx sync --hub harbor --no-views > /dev/null 2>&1 || fail "Carol could not sync the hub"
OUT="$(as carol s3 ctx route --files saltmarsh/messages/fr.json)"
has "$OUT" "Change every notice catalog together" || fail "an edit of a catalog is not pointed at the learned note: $OUT"

# --- L8: a hub that only Dana has written to takes her learned note directly, and L5: a run may propose nothing
new_hub solo dana
join dana solo
as dana s1 ctx learn collect --since 2026-11-01 "$SALT" > /dev/null || fail "Dana's collect failed"
S="$(as dana s1 ctx place session)"
echo '[]' > "$S/learn/proposals.json"
OUT="$(as dana s1 ctx learn check)" || fail "a run that proposes nothing failed: $OUT"
has "$OUT" "no proposals: that is a valid result" || fail "a run that proposes nothing is not told that is fine: $OUT"
[ ! -e "$S/items.json" ] || fail "a run that proposes nothing wrote a list"
cat > "$S/learn/proposals.json" <<'EOF'
[{"key": "learn-catalogs", "op": "new", "title": "Change every notice catalog together",
  "check": "Change en.json, fr.json and de.json together and run `make check-catalog`.",
  "applies": "You add or rename a notice key or a value it fills in.", "not": "You reword one language's text.",
  "applies_to": ["path:saltmarsh//saltmarsh/messages/*.json"], "sources": ["M2", "M6"]}]
EOF
as dana s1 ctx learn check > /dev/null || fail "Dana's proposal was refused: $(as dana s1 ctx learn check 2>&1)"
plan dana s1 solo
WT="$(as dana s1 ctx-promote start solo)"
as dana s1 ctx place apply --dir "solo=$WT" > /dev/null || fail "Dana's apply was refused"
as dana s1 ctx-promote commit solo "$WT" "learn: 1 note — catalogs" > /dev/null
as dana s1 ctx-promote publish solo "$WT" main > "$T/dana.out" 2> "$T/dana.err" || fail "Dana's publish failed: $(cat "$T/dana.err")"
grep -Eq '^pushed [0-9a-f]{7,} to main$' "$T/dana.out" || fail "Dana's note did not go to her own hub's branch: $(cat "$T/dana.out")"
has "$(on_hub solo notes/change-every-notice-catalog-together.md)" "**Applies when:**" || fail "Dana's note is not on her hub"
as dana s1 ctx learn done > /dev/null; as dana s1 ctx-promote cleanup solo "$WT" > /dev/null 2>&1

echo "OK learn"
