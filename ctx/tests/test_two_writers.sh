#!/usr/bin/env bash
# Several people write to one hub through plain git. A bare repository stands for the host; each person has a
# scratch HOME and runs the real ctx and bin/ctx-promote, as the promote skill does. Every case tests one
# requirement of the change that let several writers share a hub, named where the case starts:
#   R1  a push refused because the branch moved is fetched, replayed and pushed again, a bounded number of times
#       and never with force; a push the host refuses is not tried again (a refusal that names a protected branch
#       goes to a request instead: tests/test_review_path.sh)
#   R2  a conflict in a HUB.md append file is settled by ctx: the hub's lines stay, this writer's follow them
#   R3  a note changed on both sides stops and asks: put my edit on top, keep theirs, or add mine as a dispute;
#       nothing is merged or dropped without that answer
#   R4  ctx status and ctx pending say why each commit waits and what clears it, also for a commit whose session ended
#       before it pushed or cleaned up, and for one that waits in a hub made read-only since
#   R13 (hub routing spec) ctx never pulls or rebases a checkout of the user's own
#   and the scan before a push reads what a person typed into a merge commit of their own
#   and a note lives in one hub: a row that names two is refused, and everyone who has the note's hub reads one text
#   and ctx hub remove deletes no note that a session has committed and not pushed: it names the command that pushes it
# ctx is built from tools/ctx, which needs Go, or is the built binary CTX_BIN names.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$(mktemp -d)"; T="$(cd "$T" && pwd -P)"; export T
trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $1"; exit 1; }
has() { [[ "$1" == *"$2"* ]]; }
lines() { wc -l < "$1" | tr -d ' '; }

mkdir -p "$T/bin" "$T/real"
if [ -n "${CTX_BIN:-}" ]; then
  cp "$CTX_BIN" "$T/real/ctx"
else
  (cd "$HERE/../../tools/ctx" && go build -o "$T/real/ctx" .) || fail "could not build tools/ctx: install Go, or set CTX_BIN to a built ctx"
fi
cp "$HERE/../bin/ctx-promote" "$T/bin/ctx-promote"
cat > "$T/bin/ctx" <<'EOF'
#!/usr/bin/env bash
# The range scan is the last thing ctx-promote does before a push. MEANWHILE names what happens on the host at
# that moment, so a case can put another writer's push between this writer's replay and their push.
if [ "${1:-}" = scan ] && [ -n "${MEANWHILE:-}" ] && [[ " $* " == *" --range "* ]]; then "$MEANWHILE"; fi
exec "$T/real/ctx" "$@"
EOF
cat > "$T/bin/another-push" <<'EOF'
#!/usr/bin/env bash
# Another writer's push reaches the hub: one more line in the overview note. MOVES, when set, is how many times.
set -euo pipefail
n="$(wc -l < "$T/moved" | tr -d ' ')"
[ -z "${MOVES:-}" ] || [ "$n" -lt "$MOVES" ] || exit 0
export GIT_AUTHOR_NAME=dana GIT_AUTHOR_EMAIL=dana@example.com GIT_COMMITTER_NAME=dana GIT_COMMITTER_EMAIL=dana@example.com
git -C "$T/seed" pull -q --ff-only origin main
echo "Revision $((n + 1))." >> "$T/seed/notes/overview.md"
git -C "$T/seed" commit -q -am "overview: revision $((n + 1))"
git -C "$T/seed" push -q origin HEAD:main
git -C "$T/seed" rev-parse HEAD >> "$T/moved"
EOF
chmod +x "$T/bin/"*

export GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=maintainer GIT_AUTHOR_EMAIL=maintainer@example.com GIT_COMMITTER_NAME=maintainer GIT_COMMITTER_EMAIL=maintainer@example.com
as() { # as <person> <session> <command…>: run it as that person, in their scratch HOME
  local p="$1" s="$2"; shift 2
  (cd "$T/$p" && HOME="$T/$p" CLAUDE_CODE_SESSION_ID="$s" PATH="$T/bin:$PATH" \
    GIT_AUTHOR_NAME="$p" GIT_AUTHOR_EMAIL="$p@example.com" GIT_COMMITTER_NAME="$p" GIT_COMMITTER_EMAIL="$p@example.com" "$@")
}

# --- the shared hub: each decision adds a line to timeline.md, and nothing marks that file for a union merge
REMOTE="$T/orbit.git"; URL="file://$REMOTE"
git init -q --bare -b main "$REMOTE"; git -C "$REMOTE" config uploadpack.allowFilter true
git clone -q "$URL" "$T/seed" 2> /dev/null; mkdir -p "$T/seed/decisions" "$T/seed/notes"
cat > "$T/seed/HUB.md" <<'MD'
---
hub: orbit
format: 1
audience: human
description: Orbit sync epic (ORB)
applies_to: [repo:orbit-sync, "jira:ORB-*"]
notes:
  decision: { folder: decisions, file: "{date}-{slug}.md", require: [title, date, status] }
  note:     { folder: notes,     file: "{slug}.md",        require: [title] }
links: wikilink
append: { decision: timeline.md }
---
# Orbit sync

## What belongs here
- Decisions and notes for the Orbit sync epic (ORB-*)
MD
printf '# Timeline\n' > "$T/seed/timeline.md"
printf -- '---\ntitle: Overview\n---\nOrbit sync overview.\n' > "$T/seed/notes/overview.md"
git -C "$T/seed" add -A; git -C "$T/seed" commit -q -m "seed orbit hub"; git -C "$T/seed" push -q origin HEAD:main
hub() { git -C "$REMOTE" "$@"; }
on_hub() { hub show "main:$1"; }

for p in alice bob carol; do
  mkdir -p "$T/$p/.config/ctx"
  printf 'hubs:\n    personal:\n        path: ~/.config/ctx/local\n        mode: editable\n        vectors: false\n        format: builtin:ctx-personal\n' > "$T/$p/.config/ctx/hubs.yaml"
  as "$p" setup ctx hub add "$URL" --name orbit --editable > /dev/null 2>&1 || fail "$p could not add the hub"
  as "$p" setup ctx sync --hub orbit --no-views > /dev/null 2>&1 || fail "$p could not sync the hub"
done

N=0
stage() { # stage <person> <new|update> <target> <kind> <title> <body>: commit one confirmed write where that person's
  # ctx works on the hub, without pushing it. SES is the session and WT the checkout it used.
  local p="$1" s; N=$((N + 1)); SES="$p-$N"
  s="$(as "$p" "$SES" ctx place session)"
  printf '[{"key":"1","op":"%s","target":"%s","origin":"conversation","copies":[{"hub":"orbit","kind":"%s","title":"%s","body":"%s","fields":{"date":"2026-03-09","status":"active"}}],"picked":true,"redact":[],"allows":[]}]\n' \
    "$2" "$3" "$4" "$5" "$6" > "$s/plan.json"
  WT="$(as "$p" "$SES" ctx-promote start orbit)"
  as "$p" "$SES" ctx place apply --dir "orbit=$WT" > /dev/null
  as "$p" "$SES" ctx-promote commit orbit "$WT" "promote: $5" > /dev/null
}
publish() { # publish <person> <session> <checkout>: RC is the status of ctx-promote publish; it printed to
  # $T/<person>.out and $T/<person>.err. The session then ends, as the promote skill ends it.
  RC=0; as "$1" "$2" ctx-promote publish orbit "$3" main > "$T/$1.out" 2> "$T/$1.err" || RC=$?
  as "$1" "$2" ctx-promote cleanup orbit "$3" > /dev/null 2>&1
}
file() { # file <person> <new|update> <target> <kind> <title> <body>: stage and publish, which must succeed
  stage "$@"; publish "$1" "$SES" "$WT"
  [ "$RC" -eq 0 ] || fail "$1 could not file '$5': $(cat "$T/$1.err")"
}
clone() { echo "$T/$1/.config/ctx/hubs/orbit"; }
pending_refs() { git -C "$(clone "$1")" for-each-ref --format='%(refname)' refs/ctx/pending/; }
nothing_pending() { # nothing_pending <person>
  [ -z "$(pending_refs "$1")" ] || fail "$1 still holds a pending commit: $(pending_refs "$1")"
  [ "$(as "$1" check ctx pending)" = "nothing pending" ] || fail "$1's pending list is not empty: $(as "$1" check ctx pending)"
}
EDITABLE="ctx hub set orbit mode=editable && " # before every command the lists name for a read-only hub
take_back() { echo "  no longer wanted, or its request was closed: ${1:-}ctx-promote drop orbit <commit>, which shows its text first"; }
listed() { # listed <person> <commit> <why> <clears>: both ctx pending and ctx status show that person's one waiting commit so
  local sha subject want first=""
  [ "$(as "$1" check ctx hub show orbit --field mode)" = editable ] || first="$EDITABLE"
  sha="$(git -C "$(clone "$1")" rev-parse "$2")"; subject="$(git -C "$(clone "$1")" log -1 --format=%s "$2")"
  want="orbit: 1 commit pending"$'\n'"  ${sha:0:7} $subject"$'\n'"    waits: $3"$'\n'"    clears: $4"$'\n'"$(take_back "$first")"
  [ "$(as "$1" check ctx pending)" = "$want" ] || fail "$1's pending list reads: $(as "$1" check ctx pending)"
  has "$(as "$1" check ctx status)" "$want" || fail "$1's status does not say why the commit waits: $(as "$1" check ctx status)"
}
waiting() { listed "$1" "$(pending_refs "$1")" "$2" "$3"; } # waiting <person> <why> <clears>: listed, for the commit a pending ref keeps

# --- R1: two people file a new note at the same moment. The second push goes on top of the first.
stage bob new "" note "Parking lasts 15 minutes" "After 3 failed sign-ins the client parks for 15 minutes."; BWT="$WT" BSES="$SES"
file alice new "" note "Uploads use 4 MB chunks" "Uploads are split into 4 MB chunks."
ALICE="$(hub rev-parse main)"
publish bob "$BSES" "$BWT"
[ "$RC" -eq 0 ] || fail "Bob's note did not reach the hub after Alice's: $(cat "$T/bob.err")"
grep -Eq '^pushed [0-9a-f]{7,} to main$' "$T/bob.out" || fail "Bob's publish does not report the push: $(cat "$T/bob.out")"
has "$(on_hub notes/uploads-use-4-mb-chunks.md)" "Uploads are split into 4 MB chunks." || fail "Alice's note is not on the hub"
has "$(on_hub notes/parking-lasts-15-minutes.md)" "After 3 failed sign-ins the client parks for 15 minutes." || fail "Bob's note is not on the hub"
[ "$(hub rev-parse main~1)" = "$ALICE" ] || fail "Bob's commit is not on top of Alice's"
nothing_pending bob

# R1: both pushes run at once, in either order
stage alice new "" note "Tokens rotate daily" "Access tokens rotate every 24 hours."; AWT="$WT" ASES="$SES"
stage carol new "" note "Devices sync hourly" "A parked device syncs once an hour."; CWT="$WT" CSES="$SES"
as alice "$ASES" ctx-promote publish orbit "$AWT" main > "$T/alice.out" 2> "$T/alice.err" & PA=$!
as carol "$CSES" ctx-promote publish orbit "$CWT" main > "$T/carol.out" 2> "$T/carol.err" & PC=$!
wait "$PA" || fail "Alice's push failed beside Carol's: $(cat "$T/alice.err")"
wait "$PC" || fail "Carol's push failed beside Alice's: $(cat "$T/carol.err")"
as alice "$ASES" ctx-promote cleanup orbit "$AWT" > /dev/null 2>&1; as carol "$CSES" ctx-promote cleanup orbit "$CWT" > /dev/null 2>&1
has "$(on_hub notes/tokens-rotate-daily.md)" "Access tokens rotate every 24 hours." || fail "Alice's note is not on the hub"
has "$(on_hub notes/devices-sync-hourly.md)" "A parked device syncs once an hour." || fail "Carol's note is not on the hub"
nothing_pending alice; nothing_pending carol

# --- R2: two people file a decision at the same moment, so both add a line to timeline.md
stage bob new "" decision "Park after 3 auth failures" "After 3 failed sign-ins the client parks for 15 minutes."; BWT="$WT" BSES="$SES"
file alice new "" decision "Uploads are chunked at 4 MB" "Uploads are split into 4 MB chunks."
publish bob "$BSES" "$BWT"
[ "$RC" -eq 0 ] || fail "Bob's decision did not reach the hub after Alice's: $(cat "$T/bob.err")"
TIMELINE='# Timeline
- 2026-03-09 [[2026-03-09-uploads-are-chunked-at-4-mb]] Uploads are chunked at 4 MB
- 2026-03-09 [[2026-03-09-park-after-3-auth-failures]] Park after 3 auth failures'
[ "$(on_hub timeline.md)" = "$TIMELINE" ] || fail "timeline.md does not hold the hub's line and then Bob's: $(on_hub timeline.md)"
has "$(on_hub decisions/2026-03-09-park-after-3-auth-failures.md)" "After 3 failed sign-ins the client parks for 15 minutes." || fail "Bob's decision is not on the hub"
has "$(on_hub decisions/2026-03-09-uploads-are-chunked-at-4-mb.md)" "Uploads are split into 4 MB chunks." || fail "Alice's decision is not on the hub"
if hub cat-file -e main:.gitattributes 2> /dev/null; then fail "the hub marks a union merge, so this case proves nothing about ctx"; fi
nothing_pending bob

# R2: both decisions are pushed at once; the lines already on the hub stay where they were
stage alice new "" decision "Backoff is jittered" "Retries wait a random 1 to 5 seconds."; AWT="$WT" ASES="$SES"
stage carol new "" decision "Logs keep 30 days" "Sync logs are kept for 30 days."; CWT="$WT" CSES="$SES"
as alice "$ASES" ctx-promote publish orbit "$AWT" main > "$T/alice.out" 2> "$T/alice.err" & PA=$!
as carol "$CSES" ctx-promote publish orbit "$CWT" main > "$T/carol.out" 2> "$T/carol.err" & PC=$!
wait "$PA" || fail "Alice's decision failed beside Carol's: $(cat "$T/alice.err")"
wait "$PC" || fail "Carol's decision failed beside Alice's: $(cat "$T/carol.err")"
as alice "$ASES" ctx-promote cleanup orbit "$AWT" > /dev/null 2>&1; as carol "$CSES" ctx-promote cleanup orbit "$CWT" > /dev/null 2>&1
[ "$(on_hub timeline.md | sed -n 1,3p)" = "$TIMELINE" ] || fail "the lines the hub held moved: $(on_hub timeline.md)"
ADDED='- 2026-03-09 [[2026-03-09-backoff-is-jittered]] Backoff is jittered
- 2026-03-09 [[2026-03-09-logs-keep-30-days]] Logs keep 30 days'
[ "$(on_hub timeline.md | sed -n '4,$p' | sort)" = "$ADDED" ] || fail "timeline.md lacks a line of the two decisions: $(on_hub timeline.md)"
nothing_pending alice; nothing_pending carol

# --- R1: another push lands between Bob's replay and his push; he replays once more and lands on top of it
: > "$T/moved"
stage bob new "" note "Chunks are hashed" "Each chunk carries a SHA-256 of its bytes."
MEANWHILE="$T/bin/another-push" MOVES=1 publish bob "$SES" "$WT"
[ "$RC" -eq 0 ] || fail "Bob's note did not land after the branch moved once: $(cat "$T/bob.err")"
[ "$(hub rev-parse main~1)" = "$(cat "$T/moved")" ] || fail "Bob's commit is not on top of the push that landed meanwhile"
has "$(on_hub notes/chunks-are-hashed.md)" "Each chunk carries a SHA-256 of its bytes." || fail "Bob's note is not on the hub"
nothing_pending bob

# R1, R4: the branch moves during every try. Bob stops after five pushes, his commit waits and says why
: > "$T/moved"
stage bob new "" note "Parked devices keep their queue" "A parked device keeps its upload queue on disk."
MEANWHILE="$T/bin/another-push" publish bob "$SES" "$WT"
[ "$RC" -eq 2 ] || fail "a push that never lands must fail with status 2, got $RC: $(cat "$T/bob.err")"
[ "$(lines "$T/moved")" = 5 ] || fail "Bob tried $(lines "$T/moved") pushes, not 5"
has "$(cat "$T/bob.err")" "main moved during each of 5 tries" || fail "Bob is not told the branch kept moving: $(cat "$T/bob.err")"
if hub cat-file -e main:notes/parked-devices-keep-their-queue.md 2> /dev/null; then fail "Bob's note is on the hub although every push failed"; fi
waiting bob "the hub's branch moved during every try (5 tries)" "ctx-promote push orbit"
as bob retry ctx-promote push orbit > "$T/bob.out" 2> "$T/bob.err" || fail "Bob's retry failed on a quiet hub: $(cat "$T/bob.err")"
has "$(on_hub notes/parked-devices-keep-their-queue.md)" "A parked device keeps its upload queue on disk." || fail "Bob's note is not on the hub after his retry"
while read -r other; do
  hub merge-base --is-ancestor "$other" main || fail "the hub lost another writer's commit $other: a push was forced"
done < "$T/moved"
nothing_pending bob

# R1: the host receives Bob's push and another at once and turns Bob's down. The branch moved, so that is not the
# host's refusal: Bob tries again
cat > "$REMOTE/hooks/pre-receive" <<EOF
#!/bin/sh
# while this push is being received, another writer's push is accepted
cat > /dev/null
[ -e "$T/at-once" ] || exit 0
rm "$T/at-once"
unset GIT_DIR GIT_QUARANTINE_PATH GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
exec "$T/bin/another-push"
EOF
chmod +x "$REMOTE/hooks/pre-receive"; : > "$T/moved"; : > "$T/at-once"
stage bob new "" note "Queues drain oldest first" "A device uploads its oldest queued file first."
publish bob "$SES" "$WT"
rm "$REMOTE/hooks/pre-receive"
[ "$RC" -eq 0 ] || fail "Bob's note did not land after the host took another push first: $(cat "$T/bob.err")"
[ "$(hub rev-parse main~1)" = "$(cat "$T/moved")" ] || fail "Bob's commit is not on top of the push the host took first"
has "$(on_hub notes/queues-drain-oldest-first.md)" "A device uploads its oldest queued file first." || fail "Bob's note is not on the hub"
nothing_pending bob

# --- R1, R4: a server hook of the hub's own refuses Carol's push, in words that name no protected branch. Her push
# is tried once, and her commit waits with the host's words
cat > "$REMOTE/hooks/update" <<EOF
#!/bin/sh
echo "\$1" >> "$T/refusals"
echo "Every commit to main must name its ticket, such as ORB-412." >&2
exit 1
EOF
chmod +x "$REMOTE/hooks/update"; : > "$T/refusals"
stage carol new "" note "Sync pauses on metered networks" "The client does not upload on a metered network."
publish carol "$SES" "$WT"
[ "$RC" -eq 2 ] || fail "a refused push must fail with status 2, got $RC: $(cat "$T/carol.err")"
[ "$(lines "$T/refusals")" = 1 ] || fail "Carol pushed $(lines "$T/refusals") times against the host's refusal, not once"
has "$(cat "$T/carol.err")" "the host refused the push (Every commit to main must name its ticket, such as ORB-412." || fail "Carol is not told the host's words: $(cat "$T/carol.err")"
waiting carol "the host refused the push: Every commit to main must name its ticket, such as ORB-412. error: hook declined to update refs/heads/main" "ctx-promote push orbit, once the host allows the push"
rm "$REMOTE/hooks/update"
as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || fail "Carol's retry failed once the host allowed it: $(cat "$T/carol.err")"
has "$(on_hub notes/sync-pauses-on-metered-networks.md)" "The client does not upload on a metered network." || fail "Carol's note is not on the hub after her retry"
nothing_pending carol

# --- R3: Alice and Carol edit the same decision, and Alice's edit reaches the hub first
clash() { # clash <title> <file name>: Carol's publish stops on the question. NOTE is the decision's path, QID the question's id
  local id
  file alice new "" decision "$1" "Orbit sync retries a failed upload 7 times, then parks the device."
  NOTE="decisions/2026-03-09-$2.md"; id="$(on_hub "$NOTE" | sed -n 's/^id: //p')"
  as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
  stage carol update "orbit/$id" decision "$1" "Orbit sync retries a failed upload 7 times, then parks the device for 10 minutes."; CWT="$WT" CSES="$SES"
  file alice update "orbit/$id" decision "$1" "Orbit sync retries a failed upload 9 times with jittered backoff, then parks the device."
  THEIRS="$(hub rev-parse main)"
  publish carol "$CSES" "$CWT"
  [ "$RC" -eq 3 ] || fail "an edit to a note the hub changed meanwhile must stop with status 3, got $RC: $(cat "$T/carol.err")"
  QID="$(sed -n 's/^ *"id": "\([0-9a-f]\{12\}\)",$/\1/p' "$T/carol.out")"
}
ALICE_TEXT="Orbit sync retries a failed upload 9 times with jittered backoff, then parks the device."
CAROL_TEXT="Orbit sync retries a failed upload 7 times, then parks the device for 10 minutes."

clash "Retry budget is 7 attempts" retry-budget-is-7-attempts
# what the promote skill gets to ask with: the note, their text and this writer's text, and the three answers
grep -qF "\"note\": \"$NOTE\"" "$T/carol.out" || fail "the question does not name the note: $(cat "$T/carol.out")"
grep -F '"theirs": ' "$T/carol.out" | grep -qF "$ALICE_TEXT" || fail "the question lacks the hub's text: $(cat "$T/carol.out")"
grep -F '"mine": ' "$T/carol.out" | grep -qF "$CAROL_TEXT" || fail "the question lacks Carol's text: $(cat "$T/carol.out")"
grep -qF '"theirs_by": "alice, ' "$T/carol.out" || fail "the question does not say who changed the note on the hub: $(cat "$T/carol.out")"
[ "$(sed -n '/"answers": \[/,/\]/p' "$T/carol.out" | tr -d ' \n')" = '"answers":["top","theirs","dispute"]' ] || fail "the question does not offer the three answers: $(cat "$T/carol.out")"
# nothing was merged or dropped: the hub holds Alice's text, and Carol's commit still holds hers
[ "$(hub rev-parse main)" = "$THEIRS" ] || fail "the hub changed although Carol was not asked yet"
has "$(git -C "$(clone carol)" show "$(pending_refs carol):$NOTE")" "$CAROL_TEXT" || fail "Carol's text is not kept while the question is open"
waiting carol "$NOTE changed on the hub and here" "ctx-promote resolve orbit $QID top|theirs|dispute"
# a plain retry asks again and decides nothing; an answer the question does not offer is refused
RC=0; as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
[ "$RC" -eq 3 ] || fail "a retry before the answer must ask again with status 3, got $RC"
RC=0; as carol retry ctx-promote resolve orbit "$QID" merge > /dev/null 2>&1 || RC=$?
[ "$RC" -eq 2 ] || fail "an answer that is not top, theirs or dispute must be refused with status 2, got $RC"
RC=0; as carol retry ctx-promote resolve orbit 0123456789ab top > /dev/null 2>&1 || RC=$?
[ "$RC" -eq 2 ] || fail "an answer to a question nobody asked must be refused with status 2, got $RC"
[ "$(hub rev-parse main)" = "$THEIRS" ] || fail "the hub changed without Carol's answer"
# answer: put my edit on top of theirs
as carol answer ctx-promote resolve orbit "$QID" top > "$T/carol.out" 2> "$T/carol.err" || fail "Carol's answer 'top' failed: $(cat "$T/carol.err")"
has "$(on_hub "$NOTE")" "$CAROL_TEXT" || fail "the hub's note does not hold Carol's text after 'top'"
if has "$(on_hub "$NOTE")" "$ALICE_TEXT"; then fail "the hub's note still holds Alice's text after 'top'"; fi
[ "$(hub rev-parse main~1)" = "$THEIRS" ] || fail "Carol's edit is not on top of Alice's commit"
nothing_pending carol

# answer: keep theirs and drop mine
clash "Park time is 15 minutes" park-time-is-15-minutes
as carol answer ctx-promote resolve orbit "$QID" theirs > "$T/carol.out" 2> "$T/carol.err" || fail "Carol's answer 'theirs' failed: $(cat "$T/carol.err")"
[ "$(hub rev-parse main)" = "$THEIRS" ] || fail "the hub changed although Carol kept the hub's text"
has "$(on_hub "$NOTE")" "$ALICE_TEXT" || fail "the hub's note lost Alice's text after 'theirs'"
nothing_pending carol

# answer: keep theirs and add mine as a dispute
clash "Upload window is 6 hours" upload-window-is-6-hours
as carol answer ctx-promote resolve orbit "$QID" dispute > "$T/carol.out" 2> "$T/carol.err" || fail "Carol's answer 'dispute' failed: $(cat "$T/carol.err")"
DISPUTED="$(on_hub "$NOTE")"
has "$DISPUTED" "status: disputed" || fail "the note is not marked disputed: $DISPUTED"
has "${DISPUTED%%## Dispute*}" "$ALICE_TEXT" || fail "the hub's text is not kept above the dispute: $DISPUTED"
has "${DISPUTED#*## Dispute}" "$CAROL_TEXT" || fail "Carol's text is not in the dispute: $DISPUTED"
[ "$(hub rev-parse main~1)" = "$THEIRS" ] || fail "the dispute is not on top of Alice's commit"
nothing_pending carol

# --- nobody's note stays stuck: two people file different decisions that get the same file name. Both stay
stage bob new "" decision "Token lifetime is 24 hours" "Refresh tokens live for 24 hours."; BWT="$WT" BSES="$SES"
file alice new "" decision "Token lifetime is 24 hours" "Access tokens live for 24 hours."
publish bob "$BSES" "$BWT"
[ "$RC" -eq 0 ] || fail "Bob's decision did not land beside Alice's of the same name: $(cat "$T/bob.err")"
has "$(on_hub decisions/2026-03-09-token-lifetime-is-24-hours.md)" "Access tokens live for 24 hours." || fail "Alice's decision lost its file"
has "$(on_hub decisions/2026-03-09-token-lifetime-is-24-hours-2.md)" "Refresh tokens live for 24 hours." || fail "Bob's decision is not filed under the next free name"
on_hub timeline.md | grep -qxF -- "- 2026-03-09 [[2026-03-09-token-lifetime-is-24-hours]] Token lifetime is 24 hours" || fail "timeline.md lost Alice's line"
on_hub timeline.md | grep -qxF -- "- 2026-03-09 [[2026-03-09-token-lifetime-is-24-hours-2]] Token lifetime is 24 hours" || fail "Bob's timeline line does not point at his file: $(on_hub timeline.md)"
nothing_pending bob

# --- a note lives in one hub, because the second of two goes stale. A row for two hubs is refused and leaves nothing
# behind. In one hub, Bob finds Alice's note, and she reads what he makes of it.
two="$(as alice two ctx place session)"; WT="$(as alice two ctx-promote start orbit)"
TITLE="Retry budget is seven attempts" SEVEN="Sync clients stop after seven attempts and report the failure to the caller."
printf '[{"key":"3","op":"new","origin":"conversation","copies":[{"hub":"orbit","kind":"note","title":"%s","body":"%s"},{"hub":"personal","kind":"note","title":"%s","body":"%s","fields":{"summary":"The retry budget."}}],"picked":true}]\n' \
  "$TITLE" "$SEVEN" "$TITLE" "$SEVEN" > "$two/plan.json"
RC=0; as alice two ctx place apply --dir "orbit=$WT" > "$T/alice.out" 2> "$T/alice.err" || RC=$?
[ "$RC" -ne 0 ] || fail "a row for two hubs is not refused: $(cat "$T/alice.out")"
has "$(cat "$T/alice.out")" "row 3 has 2 copies (orbit, personal), and a note lives in one hub: pick one hub" || fail "the refusal does not name the row and say to pick one hub: $(cat "$T/alice.out")"
[ -z "$(git -C "$WT" status --porcelain)" ] && [ ! -e "$two/orbit.manifest" ] || fail "a refused row left something to commit"
[ -z "$(ls "$T/alice/.config/ctx/local/entries" 2> /dev/null)" ] || fail "a refused row wrote a personal note"
as alice two ctx-promote cleanup orbit "$WT" > /dev/null 2>&1
file alice new "" note "$TITLE" "$SEVEN"
KEY="orbit/$(on_hub notes/retry-budget-is-seven-attempts.md | sed -n 's/^id: //p')"
as bob check ctx sync --hub orbit --no-views > /dev/null 2>&1
has "$(as bob check ctx search "retry budget attempts")" "[$KEY] $TITLE" || fail "Bob does not find Alice's note: $(as bob check ctx search "retry budget attempts")"
file bob update "$KEY" note "$TITLE" "Sync clients stop after nine attempts and report the failure to the caller."
as alice check ctx sync --hub orbit --no-views > /dev/null 2>&1
has "$(as alice check ctx get "$KEY")" "stop after nine attempts" || fail "Bob's update does not reach Alice: $(as alice check ctx get "$KEY")"
[ "$(as alice check ctx search "retry budget attempts" | grep -c "$TITLE")" = 1 ] || fail "Alice finds more than one note: $(as alice check ctx search "retry budget attempts")"

# --- R13, R4: Dave registered a checkout of his own. ctx leaves it as it is and says what he has to do
mkdir -p "$T/dave/.config/ctx" "$T/dave/work"
printf 'hubs:\n    personal:\n        path: ~/.config/ctx/local\n        mode: editable\n        vectors: false\n        format: builtin:ctx-personal\n' > "$T/dave/.config/ctx/hubs.yaml"
as dave setup git clone -q "$URL" "$T/dave/work/orbit"
as dave setup ctx hub add "$URL" --name orbit --editable --path "$T/dave/work/orbit" > /dev/null 2>&1 || fail "Dave could not add his checkout"
as dave setup ctx sync --hub orbit --no-views > /dev/null 2>&1 || true
stage dave new "" note "Uploads resume after sleep" "An upload resumes where it stopped when the device wakes."; DWT="$WT" DSES="$SES"
DAVE="$(git -C "$T/dave/work/orbit" rev-parse HEAD)"
file alice new "" note "Sync skips temp files" "Files ending in .tmp are never uploaded."
publish dave "$DSES" "$DWT"
[ "$RC" -eq 2 ] || fail "Dave's push onto a moved branch must fail with status 2, got $RC: $(cat "$T/dave.err")"
has "$(cat "$T/dave.err")" "pull there yourself" || fail "Dave is not told to pull: $(cat "$T/dave.err")"
[ "$(git -C "$T/dave/work/orbit" rev-parse HEAD)" = "$DAVE" ] || fail "ctx moved the commit in Dave's own checkout"
WANT="orbit: 1 commit not pushed"$'\n'"  ${DAVE:0:7} promote: Uploads resume after sleep"$'\n'"    waits: the hub's branch moved, and ctx never pulls a checkout of your own"$'\n'"    clears: git pull in $T/dave/work/orbit, then ctx-promote push orbit"$'\n'"$(take_back)"
[ "$(as dave check ctx pending)" = "$WANT" ] || fail "Dave's pending list reads: $(as dave check ctx pending)"
has "$(as dave check ctx status)" "$WANT" || fail "Dave's status does not say why the commit waits: $(as dave check ctx status)"
as dave pull git -C "$T/dave/work/orbit" pull -q --rebase origin main
as dave retry ctx-promote push orbit > "$T/dave.out" 2> "$T/dave.err" || fail "Dave's push failed after his own pull: $(cat "$T/dave.err")"
has "$(on_hub notes/uploads-resume-after-sleep.md)" "An upload resumes where it stopped when the device wakes." || fail "Dave's note is not on the hub"
[ "$(as dave check ctx pending)" = "nothing pending" ] || fail "Dave's pending list is not empty after his push: $(as dave check ctx pending)"

# --- the scan before a push: Dave merges the hub's branch himself and resolves a conflict by hand. What he types into
# the merge stops his push, as in any other commit. The other writer's line, which a scan refuses too, does not: the
# hub holds it already.
OWN="$T/dave/work/orbit"; NOTE=notes/uploads-resume-after-sleep.md
TOKEN="gh""p_$(printf 'invented for this test' | shasum -a 256 | cut -c1-36)"
git -C "$T/seed" pull -q --ff-only origin main
echo "Run /home/dana/bin/resume to try it." >> "$T/seed/$NOTE"
git -C "$T/seed" commit -q -am "uploads: name the script"; git -C "$T/seed" push -q origin HEAD:main
echo "It waits ten seconds first." >> "$OWN/$NOTE"
as dave merge git -C "$OWN" commit -q -am "uploads: name the wait"
if as dave merge git -C "$OWN" pull -q --no-rebase origin main > /dev/null 2>&1; then fail "the two edits of $NOTE do not conflict"; fi
sed -i.orig '/^<<<<<<< /d; /^=======$/d; /^>>>>>>> /d' "$OWN/$NOTE"; rm "$OWN/$NOTE.orig"
cp "$OWN/$NOTE" "$T/resolved"
BEFORE="$(hub rev-parse main)"
for typed in "export GITHUB_TOKEN=$TOKEN" "$(printf 'Try it\342\200\213 twice.')"; do
  cp "$T/resolved" "$OWN/$NOTE"; printf '%s\n' "$typed" >> "$OWN/$NOTE"
  if [ -e "$OWN/.git/MERGE_HEAD" ]; then as dave merge git -C "$OWN" commit -q -am "Merge main"
  else as dave merge git -C "$OWN" commit -q -a --amend --no-edit; fi
  RC=0; as dave retry ctx-promote push orbit > "$T/dave.out" 2> "$T/dave.err" || RC=$?
  [ "$RC" -eq 2 ] || fail "a push of what Dave typed into the merge must stop with status 2, got $RC: $(cat "$T/dave.out" "$T/dave.err")"
  has "$(cat "$T/dave.err")" "\"where\":\"commit $(git -C "$OWN" rev-parse --short HEAD) $NOTE\"" || fail "the finding does not name the merge and the note: $(cat "$T/dave.err")"
  if has "$(cat "$T/dave.err")" "local-path"; then fail "Dave's push stops at a line the hub holds: $(cat "$T/dave.err")"; fi
  [ "$(hub rev-parse main)" = "$BEFORE" ] || fail "what Dave typed into the merge reached the hub"
done
cp "$T/resolved" "$OWN/$NOTE"; as dave merge git -C "$OWN" commit -q -a --amend --no-edit
as dave retry ctx-promote push orbit > "$T/dave.out" 2> "$T/dave.err" || fail "Dave's merge without the typed text failed to push: $(cat "$T/dave.err")"
[ "$(hub rev-parse main)" = "$(git -C "$OWN" rev-parse HEAD)" ] || fail "Dave's merge is not on the hub"
[ "$(on_hub "$NOTE")" = "$(cat "$T/resolved")" ] || fail "the note does not hold both lines: $(on_hub "$NOTE")"

# --- R4: Carol's session commits a note and ends there, with no push and no cleanup, as after a crash. Her next session
# finds the note on both lists. The command there, run as printed, puts it on the hub.
OPEN="the session that wrote it has not pushed it yet; if that session is still open, finish there"
stage carol new "" note "Albums sync last" "A device uploads its albums after its single photos."
listed carol "$(git -C "$WT" rev-parse HEAD)" "$OPEN" "ctx-promote publish orbit $WT main"
SAID="$(as carol next ctx-promote push orbit)"
[ "$SAID" = "nothing to push for orbit: the session that wrote its waiting commits has not published them (ctx pending --hub orbit says how)" ] || fail "a push while only a session's checkout holds the note says: $SAID"
as carol next bash -c "$(as carol next ctx pending | sed -n 's/^    clears: //p')" > "$T/carol.out" 2>&1 || fail "the command on Carol's list failed: $(cat "$T/carol.out")"
has "$(on_hub notes/albums-sync-last.md)" "A device uploads its albums after its single photos." || fail "Carol's note is not on the hub: $(cat "$T/carol.out")"
nothing_pending carol

# R4: she no longer wants another such note. The list names ctx-promote drop, which shows the text and what takes it back
stage carol new "" note "Videos upload at night" "A device uploads videos between 1 and 5 in the morning."
SHA="$(git -C "$WT" rev-parse HEAD)"; BEFORE="$(hub rev-parse main)"
as carol next ctx-promote drop orbit "${SHA:0:7}" > "$T/carol.out" 2>&1 || fail "ctx shows no text for a note on the list: $(cat "$T/carol.out")"
has "$(cat "$T/carol.out")" "A device uploads videos between 1 and 5 in the morning." || fail "the offer lacks the note's text: $(cat "$T/carol.out")"
listed carol "$SHA" "$OPEN" "ctx-promote publish orbit $WT main"
[ "$(grep -c '^  ctx-promote ' "$T/carol.out")" = 2 ] || fail "the offer does not name the two commands: $(cat "$T/carol.out")"
as carol next bash -ec "$(grep '^  ctx-promote ' "$T/carol.out")" > "$T/carol.err" 2>&1 || fail "the commands that take the note back failed: $(cat "$T/carol.err")"
nothing_pending carol
[ "$(hub rev-parse main)" = "$BEFORE" ] || fail "the note Carol took back is on the hub"

# --- R4: a crash damages the checkout that holds Carol's note, so git cannot read it. Both lists say that a note may wait
# there, and a push does not say that nothing does. Once she copied the note and deleted the folder, the line is gone.
stage carol new "" note "Maps load by tile" "A device loads a map one tile at a time."
: > "$(git -C "$WT" rev-parse --absolute-git-dir)/HEAD"
for LIST in "$(as carol next ctx pending)" "$(as carol next ctx status)"; do
  has "$LIST" "a note may wait where ctx cannot list it" && has "$LIST" "copy any note you still want out of $WT, then delete that folder" || fail "a list hides the damaged checkout: $LIST"
done
SAID="$(as carol next ctx-promote push orbit)"
[ "$SAID" = "nothing to push for orbit, but a note may wait where ctx cannot list it (ctx pending --hub orbit says where)" ] || fail "a push beside a damaged checkout says: $SAID"
has "$(cat "$WT/notes/maps-load-by-tile.md")" "A device loads a map one tile at a time." || fail "the damaged checkout lost the note's file"
rm -rf "$WT"
nothing_pending carol

# --- R4: a note of Carol's is kept as pending, and she makes the hub read-only. The note stays on both lists, which say
# that the hub must be made editable first. The command there, run as printed, puts it on the hub.
stage carol new "" note "Faces are grouped at night" "A device groups faces between 1 and 5 in the morning."
as carol "$SES" ctx-promote cleanup orbit "$WT" 2> /dev/null
as carol next ctx hub set orbit mode=read-only > /dev/null 2>&1
READ_ONLY=" (the hub is read-only: it must be made editable before this can be pushed)"
waiting carol "not pushed yet$READ_ONLY" "${EDITABLE}ctx-promote push orbit"
as carol next bash -c "$(as carol next ctx pending | sed -n 's/^    clears: //p')" > "$T/carol.out" 2>&1 || fail "the command on the list of a read-only hub failed: $(cat "$T/carol.out")"
has "$(on_hub notes/faces-are-grouped-at-night.md)" "A device groups faces between 1 and 5 in the morning." || fail "Carol's note is not on the hub: $(cat "$T/carol.out")"
nothing_pending carol

# --- Carol removes the hub in one session while another has committed her note and still asks whether to push it. No ref
# holds the note yet, so the removal stops and names the command that publishes it. She runs that as it was printed.
stage carol new "" note "Thumbnails wait for wifi" "A device sends thumbnails once it is on wifi."
RC=0; as carol other ctx hub remove orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
[ "$RC" -ne 0 ] || fail "the hub went while Carol's note was not pushed: $(cat "$T/carol.out")"
has "$(cat "$T/carol.err")" "  $(git -C "$WT" rev-parse HEAD | cut -c1-7) promote: Thumbnails wait for wifi" || fail "the refusal does not name Carol's commit: $(cat "$T/carol.err")"
as carol other bash -c "$(sed -n 's/^publish first: //p' "$T/carol.err")" > "$T/carol.out" 2>&1 || fail "the command the refusal named failed: $(cat "$T/carol.out")"
has "$(on_hub notes/thumbnails-wait-for-wifi.md)" "A device sends thumbnails once it is on wifi." || fail "Carol's note is not on the hub: $(cat "$T/carol.out")"
as carol other ctx hub remove orbit > "$T/carol.out" 2>&1 || fail "the hub stays although Carol's note is on it: $(cat "$T/carol.out")"
[ ! -e "$(clone carol)" ] || fail "the removed hub's folder is still there"

echo "OK two writers"
