#!/usr/bin/env bash
# A person shares a note into a hub whose branch they may not push to. A bare repository stands for the host:
# its hooks refuse a push to main in the host's own words and answer a push of any other branch as that host
# does. Each person has a scratch HOME and runs the real ctx and bin/ctx-promote, as the promote skill does.
# Every case tests one point of the review path's goal, named where the case starts:
#   Q1  after the confirm, ctx-promote publishes by the hub's rule: to the hub's branch when the host accepts that;
#       to a branch of the writer's own, with a request, when the host refuses the push as protected or HUB.md
#       says publish: request
#   Q2  on GitLab the request is opened by git push options: merge_request.create, .target, .title and
#       .remove_source_branch
#   Q3  on GitHub by gh pr create when gh is installed, else the address that opens the pull request is printed;
#       on any other host the branch name is printed
#   Q4  the person is told which of these happened
#   Q5  the refusal is read from git's report and the host's message, never from the hub's address
#   Q6  ctx status lists a note that waits in a request until the hub's branch holds it, then clears it; a request
#       that no longer merges is refreshed by rebasing ctx's own branch
#   Q7  a person takes back a note that waits, pending or in a request, after ctx showed its text: ctx status stops
#       listing it and no push sends it; without that answer nothing is dropped, and nothing on the host changes
# No case reaches a real host: the addresses the stand-ins print end in .invalid, and gh is a stand-in first on
# the PATH. tools/ctx/request_test.go owns the case with no gh at all. ctx is built from tools/ctx, which needs
# Go, or is the built binary CTX_BIN names.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$(mktemp -d)"; T="$(cd "$T" && pwd -P)"; export T
trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $1"; exit 1; }
has() { [[ "$1" == *"$2"* ]]; }

mkdir -p "$T/bin" "$T/real"
if [ -n "${CTX_BIN:-}" ]; then
  cp "$CTX_BIN" "$T/real/ctx"
else
  (cd "$HERE/../../tools/ctx" && go build -o "$T/real/ctx" .) || fail "could not build tools/ctx: install Go, or set CTX_BIN to a built ctx"
fi
cp "$HERE/../bin/ctx-promote" "$T/bin/ctx-promote"
ln -s "$T/real/ctx" "$T/bin/ctx"
cat > "$T/bin/gh" <<'EOF'
#!/usr/bin/env bash
# Stands for GitHub's gh. $T/gh says how it answers: "opens" prints the new pull request's address, as gh pr
# create does; "signed-out" answers in gh's own words when nobody is signed in. $T/gh.args keeps its arguments.
printf '[%s]\n' "$@" > "$T/gh.args"
case "$(cat "$T/gh" 2> /dev/null)" in
  opens) echo "https://github.invalid/acme/orbit/pull/7" ;;
  *)
    echo "To get started with GitHub CLI, please run:  gh auth login" >&2
    echo "Alternatively, populate the GH_TOKEN environment variable with a GitHub API authentication token." >&2
    exit 4 ;;
esac
EOF
chmod +x "$T/bin/"*

export GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=maintainer GIT_AUTHOR_EMAIL=maintainer@example.com GIT_COMMITTER_NAME=maintainer GIT_COMMITTER_EMAIL=maintainer@example.com
as() { # as <person> <session> <command…>: run it as that person, in their scratch HOME
  local p="$1" s="$2"; shift 2
  (cd "$T/$p" && HOME="$T/$p" CLAUDE_CODE_SESSION_ID="$s" PATH="$T/bin:$PATH" \
    GIT_AUTHOR_NAME="$p" GIT_AUTHOR_EMAIL="$p@example.com" GIT_COMMITTER_NAME="$p" GIT_COMMITTER_EMAIL="$p@example.com" "$@")
}

# --- the shared hub: each decision adds a line to timeline.md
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

# --- the host. $T/protect names whose words refuse a push to main; $T/host names whose words answer a push that
# went through. A push by the maintainer (MAINTAINER set) is a merge on the host and always goes through.
cat > "$REMOTE/hooks/pre-receive" <<'EOF'
#!/bin/sh
while read -r old new ref; do
  echo "$ref" >> "$T/pushes"
  [ -z "${MAINTAINER:-}" ] || continue
  if [ "$ref" != refs/heads/main ]; then
    [ ! -e "$T/branches-closed" ] || { echo "GitLab: You are not allowed to push code to this project." >&2; exit 1; }
    continue
  fi
  case "$(cat "$T/protect" 2> /dev/null)" in
    gitlab) echo "GitLab: You are not allowed to push code to protected branches on this project." >&2; exit 1 ;;
    github)
      echo "error: GH006: Protected branch update failed for refs/heads/main." >&2
      echo "error: Changes must be made through a pull request." >&2; exit 1 ;;
    github-rules)
      echo "error: GH013: Repository rule violations found for refs/heads/main." >&2
      echo "Review all repository rules at https://github.invalid/acme/orbit/rules?ref=refs%2Fheads%2Fmain" >&2
      echo "" >&2; echo "- Changes must be made through a pull request." >&2; echo "" >&2; exit 1 ;;
    gitea) echo "Gitea: Not allowed to push to protected branch main" >&2; exit 1 ;;
  esac
done
EOF
cat > "$REMOTE/hooks/post-receive" <<'EOF'
#!/bin/sh
# $T/options keeps the push options the host received, one per line; $T/requests the branches with a request.
: > "$T/options"; i=0
while [ "$i" -lt "${GIT_PUSH_OPTION_COUNT:-0}" ]; do eval "printf '%s\n' \"\$GIT_PUSH_OPTION_$i\"" >> "$T/options"; i=$((i + 1)); done
while read -r old new ref; do
  b="${ref#refs/heads/}"
  [ "$b" != main ] && [ "$new" != 0000000000000000000000000000000000000000 ] || continue
  case "$(cat "$T/host" 2> /dev/null)" in
    gitlab)
      n="$(grep -n -x -F "$b" "$T/requests" 2> /dev/null | cut -d: -f1)"
      if [ -z "$n" ] && grep -q -x merge_request.create "$T/options"; then
        echo "$b" >> "$T/requests"; n="$(wc -l < "$T/requests" | tr -d ' ')"
      fi
      if [ -n "$n" ]; then
        git update-ref "refs/merge-requests/$n/head" "$new" # GitLab keeps it after the merge removes the branch
        printf '\nView merge request for %s:\n  http://gitlab.invalid/sync/orbit/-/merge_requests/%s\n\n' "$b" "$n"
      else
        printf '\nTo create a merge request for %s, visit:\n  http://gitlab.invalid/sync/orbit/-/merge_requests/new?merge_request%%5Bsource_branch%%5D=%s\n\n' "$b" "$(printf '%s' "$b" | sed 's|/|%2F|g')"
      fi ;;
    github)
      [ "$old" != 0000000000000000000000000000000000000000 ] ||
        printf "\nCreate a pull request for '%s' on GitHub by visiting:\n     https://github.invalid/acme/orbit/pull/new/%s\n\n" "$b" "$b" ;;
  esac
done
EOF
chmod +x "$REMOTE/hooks/pre-receive" "$REMOTE/hooks/post-receive"
host() { # host <gitlab|github|plain> [<whose words protect main>]: a plain git host takes no push options
  echo "$1" > "$T/host"; rm -f "$T/protect"; [ -z "${2:-}" ] || echo "$2" > "$T/protect"
  if [ "$1" = plain ]; then hub config receive.advertisePushOptions false; else hub config receive.advertisePushOptions true; fi
  : > "$T/pushes"; : > "$T/options"
}
pushes_to_main() { grep -c -x refs/heads/main "$T/pushes" || true; }
maintainer() { # maintainer <git arguments…>: in the maintainer's clone
  git -C "$T/seed" "$@"
}
host_merges() { # host_merges <branch> [--squash]: a maintainer merges the request on the host, which removes its
  # branch, as the push option merge_request.remove_source_branch asks
  maintainer fetch -q --prune origin; maintainer reset -q --hard origin/main
  if [ "${2:-}" = --squash ]; then
    maintainer merge -q --squash "origin/$1" > /dev/null
    maintainer commit -q -m "$(maintainer log -1 --format=%s "origin/$1") (!1)"
  else
    maintainer merge -q --no-ff -m "Merge branch '$1' into 'main'" "origin/$1"
  fi
  MAINTAINER=1 maintainer push -q origin HEAD:main ":refs/heads/$1" 2> /dev/null
}
reviewer_edits() { # reviewer_edits <branch> <file> <line>: a reviewer adds a line to the note on the request's branch
  maintainer fetch -q --prune origin; maintainer checkout -q --detach "origin/$1"
  echo "$3" >> "$T/seed/$2"
  maintainer commit -q -am "review: $3"
  MAINTAINER=1 maintainer push -q origin "HEAD:refs/heads/$1" 2> /dev/null
  maintainer checkout -q main
}
hub_gets_decision() { # hub_gets_decision <title> <slug>: another writer's decision reaches the hub, with its timeline line
  maintainer fetch -q --prune origin; maintainer reset -q --hard origin/main
  printf -- '---\ntitle: %s\ndate: "2026-03-09"\nstatus: active\n---\n%s.\n' "$1" "$1" > "$T/seed/decisions/2026-03-09-$2.md"
  echo "- 2026-03-09 [[2026-03-09-$2]] $1" >> "$T/seed/timeline.md"
  maintainer add -A; maintainer commit -q -m "promote: $1"
  MAINTAINER=1 maintainer push -q origin HEAD:main 2> /dev/null
}

for p in bob carol erin; do
  mkdir -p "$T/$p/.config/ctx"
  printf 'hubs:\n    personal:\n        path: ~/.config/ctx/local\n        mode: editable\n        vectors: false\n        format: builtin:ctx-personal\n' > "$T/$p/.config/ctx/hubs.yaml"
  as "$p" setup ctx hub add "$URL" --name orbit --editable > /dev/null 2>&1 || fail "$p could not add the hub"
  as "$p" setup ctx sync --hub orbit --no-views > /dev/null 2>&1 || fail "$p could not sync the hub"
done

N=0
stage() { # stage <person> <kind> <title> <body> [<entry>]: commit one confirmed new note, or an edit of that entry,
  # where that person's ctx works on the hub, without pushing it. SES is the session and WT the checkout it used.
  local p="$1" s; N=$((N + 1)); SES="$p-$N"
  s="$(as "$p" "$SES" ctx place session)"
  printf '[{"key":"1","op":"%s","target":"%s","origin":"conversation","copies":[{"hub":"orbit","kind":"%s","title":"%s","body":"%s","fields":{"date":"2026-03-09","status":"active"}}],"picked":true,"redact":[],"allows":[]}]\n' \
    "$([ -n "${5:-}" ] && echo update || echo new)" "${5:+orbit/$5}" "$2" "$3" "$4" > "$s/plan.json"
  WT="$(as "$p" "$SES" ctx-promote start orbit)"
  as "$p" "$SES" ctx place apply --dir "orbit=$WT" > /dev/null
  as "$p" "$SES" ctx-promote commit orbit "$WT" "promote: $3" > /dev/null
}
share() { # share <person> <kind> <title> <body> [<entry>]: stage it and publish it, as after the person's confirm. RC is the
  # status of ctx-promote publish; it printed to $T/<person>.out and $T/<person>.err. The session then ends.
  stage "$@"
  RC=0; as "$1" "$SES" ctx-promote publish orbit "$WT" main > "$T/$1.out" 2> "$T/$1.err" || RC=$?
  as "$1" "$SES" ctx-promote cleanup orbit "$WT" > /dev/null 2>&1
}
requested() { # requested <person> <slug of the title> <why the commit did not go to main>: the publish succeeded and
  # told the person the branch it pushed to. BRANCH is that branch and SHA the commit, as the host holds them.
  [ "$RC" -eq 0 ] || fail "$1's publish failed: $(cat "$T/$1.err")"
  BRANCH="$(sed -n '1s/^pushed [0-9a-f]\{7,\} to branch \([^ ,]*\), not to main: .*$/\1/p' "$T/$1.out")"
  [[ "$BRANCH" =~ ^ctx/$1/[0-9]{8}-[0-9]{6}-$2$ ]] || fail "$1 is not told a branch of their own (ctx/$1/<time>-$2): $(cat "$T/$1.out")"
  SHA="$(hub rev-parse -q --verify "refs/heads/$BRANCH")" || fail "the host has no branch $BRANCH"
  [ "$(sed -n 1p "$T/$1.out")" = "pushed ${SHA:0:7} to branch $BRANCH, not to main: $3" ] || fail "$1 is not told what was pushed where and why: $(sed -n 1p "$T/$1.out")"
  [ "$(sed -n 3p "$T/$1.out")" = "ctx status lists it until main holds it" ] || fail "$1 is not told where the note is listed: $(cat "$T/$1.out")"
}
clone() { echo "$T/$1/.config/ctx/hubs/orbit"; }
refs() { git -C "$(clone "$1")" for-each-ref --format='%(refname)' "refs/ctx/$2/"; }
TAKE_BACK="  no longer wanted, or its request was closed: ctx-promote drop orbit <commit>, which shows its text first"
listed() { # listed <person> <repository> <commit> <why> <clears>: ctx pending and ctx status both list that one commit so
  local subject want
  subject="$(git -C "$2" log -1 --format=%s "$3")"
  want="orbit: 1 commit in a request"$'\n'"  ${3:0:7} $subject"$'\n'"    waits: $4"$'\n'"    clears: $5"$'\n'"$TAKE_BACK"
  [ "$(as "$1" check ctx pending)" = "$want" ] || fail "$1's pending list reads: $(as "$1" check ctx pending)"$'\n'"want: $want"
  has "$(as "$1" check ctx status)" "$want" || fail "$1's status does not list the request: $(as "$1" check ctx status)"
}
nothing_waits() { # nothing_waits <person>: after their next fetch of the hub
  as "$1" sync ctx sync --hub orbit --no-views > /dev/null 2>&1 || true
  [ "$(as "$1" check ctx pending)" = "nothing pending" ] || fail "$1's pending list is not empty: $(as "$1" check ctx pending)"
  if has "$(as "$1" check ctx status)" "orbit: "; then fail "$1's status still lists a commit: $(as "$1" check ctx status)"; fi
  [ ! -d "$(clone "$1")" ] || [ -z "$(refs "$1" request)$(refs "$1" pending)" ] || fail "$1 still holds a ref: $(refs "$1" request) $(refs "$1" pending)"
}

# --- Q1: the host accepts a push to main, so the note goes there and no branch is made
host gitlab
share carol note "Uploads use 4 MB chunks" "Uploads are split into 4 MB chunks."
[ "$RC" -eq 0 ] || fail "Carol's note did not reach a hub that takes direct pushes: $(cat "$T/carol.err")"
grep -Eq '^pushed [0-9a-f]{7,} to main$' "$T/carol.out" || fail "Carol is not told the push went to main: $(cat "$T/carol.out")"
has "$(on_hub notes/uploads-use-4-mb-chunks.md)" "Uploads are split into 4 MB chunks." || fail "Carol's note is not on the hub's branch"
[ -z "$(hub for-each-ref refs/heads/ctx/)" ] || fail "a branch was made although the host took the push to main"
nothing_waits carol

# --- Q1, Q2, Q4, Q5: GitLab refuses the push to main as protected. The commit goes to a branch of Carol's own and
# the push options open the merge request; the push to main is tried once
host gitlab gitlab
MAIN="$(hub rev-parse main)"
share carol note "Sync pauses on metered networks" "The client does not upload on a metered network."
requested carol promote-sync-pauses-on-metered-networks "main is protected on this hub's host"
MR="http://gitlab.invalid/sync/orbit/-/merge_requests/1"
[ "$(sed -n 2p "$T/carol.out")" = "opened merge request $MR" ] || fail "Carol is not told the merge request GitLab opened: $(cat "$T/carol.out")"
[ "$(cat "$T/options")" = "merge_request.create
merge_request.target=main
merge_request.title=promote: Sync pauses on metered networks
merge_request.remove_source_branch" ] || fail "GitLab did not receive the four push options: $(cat "$T/options")"
[ "$(pushes_to_main)" = 1 ] || fail "the refused push to main was tried $(pushes_to_main) times, not once"
[ "$(hub rev-parse main)" = "$MAIN" ] || fail "main changed although the host protects it"
has "$(hub show "$BRANCH:notes/sync-pauses-on-metered-networks.md")" "The client does not upload on a metered network." || fail "Carol's branch does not hold her note"
[ "$(hub rev-parse "$BRANCH~1")" = "$MAIN" ] || fail "Carol's branch does not sit on the hub's branch"
[ -z "$(refs carol pending)" ] || fail "the commit is kept as pending although its request holds it"
# Q6: it is listed while the request is open, and cleared once main holds it
listed carol "$(clone carol)" "$SHA" "in merge request $MR until main holds it" "the merge request merging on the host"
# Q4: a push meanwhile has nothing to send, says where the commit is, and leaves the request as it is
SAID="$(as carol retry ctx-promote push orbit 2>&1)" || fail "a push while the request waits failed: $SAID"
[ "$SAID" = "nothing to push for orbit: its commits wait in a request (ctx pending --hub orbit says where)" ] || fail "a push while the request waits says: $SAID"
[ "$(hub rev-parse "refs/heads/$BRANCH")" = "$SHA" ] || fail "a push while the request waits moved Carol's branch"
host_merges "$BRANCH"
nothing_waits carol

# Q6: a request the host merged as one squashed commit clears as well
share carol note "Devices sync hourly" "A parked device syncs once an hour."
requested carol promote-devices-sync-hourly "main is protected on this hub's host"
host_merges "$BRANCH" --squash
if hub merge-base --is-ancestor "$SHA" main; then fail "the fixture did not squash: main contains Carol's own commit"; fi
nothing_waits carol

# Q6: a reviewer edited Carol's note on the request's branch before the squash, so main holds the edited note and
# never her text. The request is over all the same: at her next fetch
share carol note "Retries back off" "A failed upload waits twice as long each time."
requested carol promote-retries-back-off "main is protected on this hub's host"
reviewer_edits "$BRANCH" notes/retries-back-off.md "The longest wait is 10 minutes."
host_merges "$BRANCH" --squash
nothing_waits carol
# and at a push before that fetch, which asks her nothing about a note main already holds
share carol note "Uploads resume by chunk" "A stopped upload resumes at the first missing chunk."
requested carol promote-uploads-resume-by-chunk "main is protected on this hub's host"
MR="$(sed -n 's/^opened merge request //p' "$T/carol.out")"
reviewer_edits "$BRANCH" notes/uploads-resume-by-chunk.md "The gateway lists the missing chunks."
host_merges "$BRANCH" --squash
RC=0; SAID="$(as carol retry ctx-promote push orbit 2>&1)" || RC=$?
[ "$RC" -eq 0 ] || fail "a push after the edited request merged ends with status $RC: $SAID"
[ "$SAID" = "nothing of merge request $MR is left to merge: main already holds its changes" ] || fail "a push after the edited request merged says: $SAID"
nothing_waits carol

# Q6: git before 2.38 cannot try a merge, so a sync cannot tell that the edited note merged. The push still asks Carol
# which text to keep, and keeping theirs, the merged one, ends it
mkdir -p "$T/old-git"; NEWER="$PATH"
cat > "$T/old-git/git" <<EOF
#!/bin/sh
case " \$* " in *" merge-tree --write-tree "*) echo "usage: git merge-tree <base-tree> <branch1> <branch2>" >&2; exit 129 ;; esac
exec "$(command -v git)" "\$@"
EOF
chmod +x "$T/old-git/git"; PATH="$T/old-git:$PATH"
share carol note "Sleeping devices hold no lock" "A device drops its lock before it sleeps."
requested carol promote-sleeping-devices-hold-no-lock "main is protected on this hub's host"
MR="$(sed -n 's/^opened merge request //p' "$T/carol.out")"
reviewer_edits "$BRANCH" notes/sleeping-devices-hold-no-lock.md "The gateway frees a lock after a minute."
as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
host_merges "$BRANCH" --squash
as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
listed carol "$(clone carol)" "$SHA" "in merge request $MR until main holds it" "the merge request merging on the host"
RC=0; ASKED="$(as carol retry ctx-promote push orbit 2> "$T/carol.err")" || RC=$?
[ "$RC" -eq 3 ] || fail "with an older git Carol's push ends with status $RC: $ASKED $(cat "$T/carol.err")"
QID="$(as carol check ctx pending | sed -n 's/^    clears: ctx-promote resolve orbit \([^ ]*\) .*/\1/p')"
as carol retry ctx-promote resolve orbit "$QID" theirs > /dev/null 2>&1 || fail "Carol's answer did not end her request with an older git"
nothing_waits carol
PATH="$NEWER"

# --- Q6: another decision reaches the hub, so Carol's request no longer merges: both add a line to timeline.md.
# ctx status says so, and her push rebases ctx's own branch
share carol decision "Park after 3 auth failures" "After 3 failed sign-ins the client parks for 15 minutes."
requested carol promote-park-after-3-auth-failures "main is protected on this hub's host"
MR="$(sed -n 's/^opened merge request //p' "$T/carol.out")"
hub_gets_decision "Uploads are chunked at 4 MB" uploads-are-chunked-at-4-mb
as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
listed carol "$(clone carol)" "$SHA" "merge request $MR no longer merges into main: the hub changed" "ctx-promote push orbit, which rebases ctx's own branch $BRANCH and updates the request"
# Q4: while the hub is out of reach, that push says so and fails, and when the host refuses her fetch it says that. The
# stand-in for ssh prints the words in SSH_SAYS and ends the connection
cat > "$T/ssh-says" <<'EOF'
#!/bin/sh
printf '%s\n' "$SSH_SAYS" >&2
exit 1
EOF
chmod +x "$T/ssh-says"
mv "$REMOTE" "$REMOTE.away"
RC=0; as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
mv "$REMOTE.away" "$REMOTE"
[ "$RC" -eq 2 ] || fail "a push that could not reach the hub to refresh a request ends with status $RC: $(cat "$T/carol.out" "$T/carol.err")"
[[ "$(cat "$T/carol.err")" == "ctx-promote: could not reach the hub ("*"); its requests stay as they are: run ctx-promote push orbit when it is reachable" ]] || fail "Carol is not told the hub is out of reach: $(cat "$T/carol.err")"
[ ! -s "$T/carol.out" ] || fail "a push that could not reach the hub also says: $(cat "$T/carol.out")"
git -C "$(clone carol)" config remote.origin.url git@github.invalid:sync/orbit.git
RC=0; SSH_SAYS="ERROR: Repository not found." GIT_SSH_COMMAND="$T/ssh-says" as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
git -C "$(clone carol)" config remote.origin.url "$URL"
[ "$RC" -eq 2 ] || fail "a push whose fetch the host refuses ends with status $RC while a request waits: $(cat "$T/carol.out" "$T/carol.err")"
[ "$(cat "$T/carol.err")" = "ctx-promote: the host refused the push (Repository not found.); its requests stay as they are" ] || fail "Carol is not told the host refused her while a request waits: $(cat "$T/carol.err")"
[ ! -s "$T/carol.out" ] || fail "a push whose fetch the host refuses also says: $(cat "$T/carol.out")"
listed carol "$(clone carol)" "$SHA" "merge request $MR no longer merges into main: the hub changed" "ctx-promote push orbit, which rebases ctx's own branch $BRANCH and updates the request"
: > "$T/pushes"
as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || fail "Carol's push did not refresh her request: $(cat "$T/carol.err")"
NEW="$(hub rev-parse "$BRANCH")"
[ "$(cat "$T/carol.out")" = "rebased branch $BRANCH onto main and pushed ${NEW:0:7}: merge request $MR merges again" ] || fail "Carol is not told her request was refreshed: $(cat "$T/carol.out") $(cat "$T/carol.err")"
[ "$(hub rev-parse "$BRANCH~1")" = "$(hub rev-parse main)" ] || fail "Carol's branch was not rebased onto the hub's branch"
[ "$(hub show "$BRANCH:timeline.md")" = "# Timeline
- 2026-03-09 [[2026-03-09-uploads-are-chunked-at-4-mb]] Uploads are chunked at 4 MB
- 2026-03-09 [[2026-03-09-park-after-3-auth-failures]] Park after 3 auth failures" ] || fail "the rebased timeline does not hold the hub's line and then Carol's: $(hub show "$BRANCH:timeline.md")"
[ "$(pushes_to_main)" = 0 ] || fail "refreshing a request pushed to main"
listed carol "$(clone carol)" "$NEW" "in merge request $MR until main holds it" "the merge request merging on the host"
host_merges "$BRANCH"
nothing_waits carol

# Q6: a squashed decision clears as well when the next decision, with a timeline line of its own, reached main
# before Carol's next fetch
share carol decision "Uploads stop on low battery" "The client stops uploads below 2 percent battery."
requested carol promote-uploads-stop-on-low-battery "main is protected on this hub's host"
host_merges "$BRANCH" --squash
hub_gets_decision "Downloads come first" downloads-come-first
nothing_waits carol

# Q6: ctx's own branch only. A reviewer added a commit to Bob's branch, so his push leaves it as it is
share bob decision "Logs keep 30 days" "Sync logs are kept for 30 days."
requested bob promote-logs-keep-30-days "main is protected on this hub's host"
MR="$(sed -n 's/^opened merge request //p' "$T/bob.out")"
reviewer_edits "$BRANCH" decisions/2026-03-09-logs-keep-30-days.md "Reviewed: 30 days matches the retention policy."
REVIEWED="$(hub rev-parse "$BRANCH")"
hub_gets_decision "Backoff is jittered" backoff-is-jittered
as bob sync ctx sync --hub orbit --no-views > /dev/null 2>&1
as bob retry ctx-promote push orbit > "$T/bob.out" 2> "$T/bob.err" || fail "Bob's push failed: $(cat "$T/bob.err")"
[ "$(hub rev-parse "$BRANCH")" = "$REVIEWED" ] || fail "ctx replaced a branch that holds a reviewer's commit"
has "$(cat "$T/bob.err")" "branch $BRANCH is not as ctx left it on the host" || fail "Bob is not told why his branch was left: $(cat "$T/bob.err")"
listed bob "$(clone bob)" "$SHA" "merge request $MR no longer merges into main, and branch $BRANCH is not as ctx left it on the host, so ctx does not replace it" "a rebase of that branch by whoever changed it, or the request merging on the host"
# With an older git no sync notices the reviewer's commit on Erin's branch. His push rebases his decision, and
# replaces the branch only if it still ends where ctx left it, so that commit stays all the same
PATH="$T/old-git:$PATH"
share erin decision "Chunks expire after 7 days" "The gateway deletes a chunk nobody fetched for 7 days."
requested erin promote-chunks-expire-after-7-days "main is protected on this hub's host"
reviewer_edits "$BRANCH" decisions/2026-03-09-chunks-expire-after-7-days.md "Reviewed: 7 days covers a long weekend."
REVIEWED="$(hub rev-parse "$BRANCH")"
hub_gets_decision "Gateways log in UTC" gateways-log-in-utc
as erin retry ctx-promote push orbit > "$T/erin.out" 2> "$T/erin.err" || fail "Erin's push failed: $(cat "$T/erin.err")"
[ "$(hub rev-parse "$BRANCH")" = "$REVIEWED" ] || fail "ctx replaced a branch that a reviewer changed after ctx last looked"
has "$(cat "$T/erin.err")" "branch $BRANCH is not as ctx left it on the host" || fail "Erin is not told why his branch was left: $(cat "$T/erin.err")"
PATH="$NEWER"

# Q6: Carol and another writer edited the same note, so her request no longer merges and her push asks which text to
# keep. A reviewer settles that on the request's branch first: the request merges again, her question is gone, and her
# push leaves the branch as it is
as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
CHUNKS=notes/uploads-use-4-mb-chunks.md
share carol note "Uploads use 4 MB chunks" "Uploads are split into 4 MB chunks, 8 MB on Wi-Fi." "$(on_hub "$CHUNKS" | sed -n 's/^id: //p')"
requested carol promote-uploads-use-4-mb-chunks "main is protected on this hub's host"
MR="$(sed -n 's/^opened merge request //p' "$T/carol.out")"
maintainer fetch -q --prune origin; maintainer reset -q --hard origin/main
settles() { # settles <text>: the maintainer's clone gives the note that text
  sed "s/^Uploads are split into .*/$1/" "$T/seed/$CHUNKS" > "$T/chunks.md"; cp "$T/chunks.md" "$T/seed/$CHUNKS"
}
settles "Uploads are split into 4 MB chunks, 1 MB on a metered network."
maintainer commit -q -am "promote: Uploads use 4 MB chunks"; MAINTAINER=1 maintainer push -q origin HEAD:main 2> /dev/null
RC=0; as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
[ "$RC" -eq 3 ] || fail "the fixture holds no conflict to settle: Carol's push ends with status $RC: $(cat "$T/carol.out" "$T/carol.err")"
has "$(as carol check ctx pending)" "$CHUNKS changed on the hub and here" || fail "Carol's pending list does not ask: $(as carol check ctx pending)"
maintainer checkout -q --detach "origin/$BRANCH"
maintainer merge -q -s ours -m "Merge branch 'main' into '$BRANCH'" origin/main
settles "Uploads are split into 4 MB chunks, 8 MB on Wi-Fi and 1 MB on a metered network."
maintainer commit -q --amend -a --no-edit; REVIEWED="$(maintainer rev-parse HEAD)"
MAINTAINER=1 maintainer push -q origin "HEAD:refs/heads/$BRANCH" 2> /dev/null; maintainer checkout -q main
as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
listed carol "$(clone carol)" "$SHA" "in merge request $MR until main holds it" "the merge request merging on the host"
RC=0; as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
[ "$RC" -eq 0 ] || fail "Carol is asked about a conflict a reviewer settled (status $RC): $(cat "$T/carol.out" "$T/carol.err")"
has "$(cat "$T/carol.err")" "branch $BRANCH is not as ctx left it on the host" || fail "Carol is not told why her branch was left: $(cat "$T/carol.err")"
[ "$(hub rev-parse "$BRANCH")" = "$REVIEWED" ] || fail "ctx replaced the branch a reviewer settled"
listed carol "$(clone carol)" "$SHA" "in merge request $MR until main holds it" "the merge request merging on the host"
host_merges "$BRANCH" --squash
nothing_waits carol

# Q6: on a host with no request ctx knows of, the squash removes the branch and all it said. The reviewer's edit that ctx
# saw while the branch was there still shows that main holds Carol's note
host plain gitea
share carol note "Drained gateways close last" "A gateway closes once its last chunk is stored."
requested carol promote-drained-gateways-close-last "main is protected on this hub's host"
reviewer_edits "$BRANCH" notes/drained-gateways-close-last.md "Draining takes 2 minutes at most."
as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
host_merges "$BRANCH" --squash
nothing_waits carol
# and when the reviewer changed the branch once more, unseen, nothing shows it. ctx lists the note as no longer merging,
# and her push asks: keeping theirs, the merged text, ends it
share carol note "Clients retry on 503" "A client that reads 503 retries the chunk."
requested carol promote-clients-retry-on-503 "main is protected on this hub's host"
maintainer fetch -q --prune origin; maintainer checkout -q --detach "origin/$BRANCH"
echo "It waits a second first." >> "$T/seed/notes/clients-retry-on-503.md"
printf -- '---\ntitle: Gateway status codes\n---\nThe gateway answers 503 while it drains.\n' > "$T/seed/notes/gateway-status-codes.md"
maintainer add -A; maintainer commit -q -m "review: say how long, and add the gateway's codes"
MAINTAINER=1 maintainer push -q origin "HEAD:refs/heads/$BRANCH" 2> /dev/null
as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
listed carol "$(clone carol)" "$SHA" "on branch $BRANCH, with no request open yet" "opening a request for that branch on the hub's host, then its merge"
maintainer rm -q notes/gateway-status-codes.md; maintainer commit -q -m "review: the gateway's codes come in a note of their own"
MAINTAINER=1 maintainer push -q origin "HEAD:refs/heads/$BRANCH" 2> /dev/null; maintainer checkout -q main
host_merges "$BRANCH" --squash
as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
listed carol "$(clone carol)" "$SHA" "branch $BRANCH no longer merges into main: the hub changed" "ctx-promote push orbit, which rebases ctx's own branch $BRANCH and updates the request"
RC=0; as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
[ "$RC" -eq 3 ] || fail "Carol's push does not ask which text to keep (status $RC): $(cat "$T/carol.out" "$T/carol.err")"
QID="$(as carol check ctx pending | sed -n 's/^    clears: ctx-promote resolve orbit \([^ ]*\) .*/\1/p')"
[ -n "$QID" ] || fail "Carol's pending list does not say how to answer: $(as carol check ctx pending)"
as carol retry ctx-promote resolve orbit "$QID" theirs > /dev/null 2>&1 || fail "Carol's answer did not end the request whose branch is gone"
nothing_waits carol

# --- Q1: HUB.md says publish: request. The host would take a push to main, and none is tried
host gitlab
hub_says() { # hub_says <subject> [<line>…]: a maintainer gives HUB.md exactly these lines beyond the seeded ones
  local subject="$1"; shift
  maintainer fetch -q --prune origin; maintainer reset -q --hard origin/main
  [ -f "$T/HUB.md" ] || cp "$T/seed/HUB.md" "$T/HUB.md"
  EXTRA="$(printf '%s\n' "$@")" awk '{ print } /^links: wikilink$/ && ENVIRON["EXTRA"] != "" { print ENVIRON["EXTRA"] }' "$T/HUB.md" > "$T/seed/HUB.md"
  maintainer commit -q -am "hub: $subject"; MAINTAINER=1 maintainer push -q origin HEAD:main 2> /dev/null
  : > "$T/pushes"
}
hub_says "notes arrive through requests" "publish: request"
hub show main:HUB.md | grep -q -x 'publish: request' || fail "the fixture's HUB.md does not say publish: request"
share carol note "Tokens rotate daily" "Access tokens rotate every 24 hours."
requested carol promote-tokens-rotate-daily "this hub's HUB.md says publish: request"
has "$(sed -n 2p "$T/carol.out")" "opened merge request http://gitlab.invalid/sync/orbit/-/merge_requests/" || fail "Carol is not told the merge request: $(cat "$T/carol.out")"
[ "$(pushes_to_main)" = 0 ] || fail "a push to main was tried although HUB.md says publish: request"
if hub cat-file -e main:notes/tokens-rotate-daily.md 2> /dev/null; then fail "Carol's note is on main although HUB.md says publish: request"; fi
host_merges "$BRANCH"
nothing_waits carol

# Q1: another line of HUB.md is wrong. A commit that already waits still goes through a request, never to main,
# which this host would let it reach
stage carol note "Clocks are not trusted" "The gateway stamps each chunk with its own clock."
as carol "$SES" ctx-promote cleanup orbit "$WT" > /dev/null 2>&1
hub_says "a duration ctx cannot read" "publish: request" "stale_after: { note: soon }"
RC=0; as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
requested carol promote-clocks-are-not-trusted "this hub's HUB.md says publish: request"
[ "$(pushes_to_main)" = 0 ] || fail "a push to main was tried although HUB.md says publish: request beside a wrong line"
hub_says "notes arrive through requests" "publish: request"
host_merges "$BRANCH"
nothing_waits carol
# and a rule that is neither push nor request stops the push, with the reason
stage carol note "Gateways share no state" "Any gateway can take any chunk."
as carol "$SES" ctx-promote cleanup orbit "$WT" > /dev/null 2>&1
hub_says "a rule ctx does not know" "publish: review"
RC=0; as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
[ "$RC" -eq 2 ] || fail "a push under a rule ctx does not know ends with status $RC: $(cat "$T/carol.out" "$T/carol.err")"
[ ! -s "$T/pushes" ] || fail "something was pushed under a rule ctx does not know: $(cat "$T/pushes")"
WRONG='HUB.md publish must be push or request, got "review"'
[ "$(cat "$T/carol.err")" = "ctx-promote: nothing was pushed ($WRONG); the commit stays pending: correct HUB.md on the hub, then run ctx-promote push orbit" ] || fail "Carol is not told what is wrong with the rule: $(cat "$T/carol.err")"
has "$(as carol check ctx pending)" "waits: the hub's publish rule cannot be read: $WRONG" || fail "the pending list does not say why: $(as carol check ctx pending)"
hub_says "notes are pushed again"
as carol retry ctx-promote push orbit > /dev/null 2>&1 || fail "Carol's push failed once HUB.md was corrected"
nothing_waits carol

# --- Q1: the host takes no branch from Carol either. Her commit is kept and waits with the host's words; once the
# host takes her branch, her push opens the request for it
host gitlab gitlab; : > "$T/branches-closed"
share carol note "Chunks are hashed" "Each chunk carries a SHA-256 of its bytes."
[ "$RC" -eq 2 ] || fail "a publish the host refuses twice must fail with status 2, got $RC: $(cat "$T/carol.err")"
has "$(cat "$T/carol.err")" "the host refused the push (GitLab: You are not allowed to push code to this project.); the commit stays pending" || fail "Carol is not told the host's words: $(cat "$T/carol.err")"
KEPT="$(refs carol pending)"; [ -n "$KEPT" ] || fail "Carol's commit was not kept when the host refused her branch"
has "$(as carol check ctx pending)" "waits: the host refused the push: GitLab: You are not allowed to push code to this project." || fail "the pending list does not say why: $(as carol check ctx pending)"
rm "$T/branches-closed"
RC=0; as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
requested carol promote-chunks-are-hashed "main is protected on this hub's host"
[ -z "$(refs carol pending)" ] || fail "the commit is still kept as pending although its request holds it"
MR="$(sed -n 's/^opened merge request //p' "$T/carol.out")"
listed carol "$(clone carol)" "$SHA" "in merge request $MR until main holds it" "the merge request merging on the host"
host_merges "$BRANCH"
nothing_waits carol

# --- Q4, Q5: GitLab ends the push before git reports on any branch, as it does to a Reporter, who may push nothing.
# That is the host's refusal in its own words, not a hub out of reach, and it opens no request. The stand-in for ssh
# answers as gitlab-shell does (its internal/console/console.go)
cat > "$T/ssh-reporter" <<'EOF'
#!/bin/sh
ruler="========================================================================"
printf 'remote: \nremote: %s\nremote: \nremote: You are not allowed to push code to this project.\nremote: \nremote: %s\nremote: \n' "$ruler" "$ruler" >&2
exit 1
EOF
chmod +x "$T/ssh-reporter"
host gitlab
git -C "$(clone carol)" config remote.origin.pushurl git@gitlab.invalid:sync/orbit.git
export GIT_SSH_COMMAND="$T/ssh-reporter"
share carol note "Hashes are checked on arrival" "The gateway checks the SHA-256 of each chunk."
unset GIT_SSH_COMMAND
[ "$RC" -eq 2 ] || fail "a publish GitLab ends must fail with status 2, got $RC: $(cat "$T/carol.out")"
[ "$(cat "$T/carol.err")" = "ctx-promote: the host refused the push (You are not allowed to push code to this project.); the commit stays pending" ] || fail "Carol is not told GitLab's words: $(cat "$T/carol.err")"
has "$(as carol check ctx pending)" "waits: the host refused the push: You are not allowed to push code to this project." || fail "the pending list does not say GitLab refused: $(as carol check ctx pending)"
[ -z "$(refs carol request)" ] || fail "a request is recorded although GitLab took nothing from Carol"
git -C "$(clone carol)" config --unset remote.origin.pushurl
as carol retry ctx-promote push orbit > /dev/null 2>&1 || fail "Carol's push failed once GitLab let her push"
nothing_waits carol

# --- Q4, Q5: GitHub ends the push as early for a person who may only read, and over ssh its words have no remote:
# prefix. They are the host's refusal, for a push to main as for one to a branch. A connection that fails after the
# fetch still reads as a hub out of reach, also when a ProxyCommand reports that in an ERROR: line of its own
over_ssh() { # over_ssh <words> <what Carol is told> <why ctx pending says it waits>: her push over a connection that
  # prints those words and ends. Her commit stays pending
  RC=0; SSH_SAYS="$1" GIT_SSH_COMMAND="$T/ssh-says" as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
  [ "$RC" -eq 2 ] || fail "a push that ended with '$1' must fail with status 2, got $RC: $(cat "$T/carol.out" "$T/carol.err")"
  [ "$(cat "$T/carol.err")" = "ctx-promote: $2" ] || fail "after '$1' Carol is told: $(cat "$T/carol.err")"
  has "$(as carol check ctx pending)" "    waits: $3" || fail "after '$1' the pending list says: $(as carol check ctx pending)"
  [ -n "$(refs carol pending)" ] && [ -z "$(refs carol request)" ] || fail "after '$1' Carol's commit does not wait as pending: $(refs carol pending) $(refs carol request)"
}
READER="Permission to sync/orbit.git denied to carol."
READ_KEY="The key you are authenticating with has been marked as read only."
host github
stage carol note "Readers keep their notes" "A note from a person who may only read stays on their computer."
as carol "$SES" ctx-promote cleanup orbit "$WT" > /dev/null 2>&1
git -C "$(clone carol)" config remote.origin.pushurl git@github.invalid:sync/orbit.git
for WORDS in "$READER" "$READ_KEY"; do
  over_ssh "ERROR: $WORDS" "the host refused the push ($WORDS); the commit stays pending" \
    "the host refused the push: $WORDS"$'\n'"    clears: ctx-promote push orbit, once the host allows the push"
done
LOST="fatal: Could not read from remote repository."
for WORDS in "ssh: connect to host github.invalid port 22: Operation timed out" \
  "ERROR: (gcloud.compute.start-iap-tunnel) Error while connecting [4003: 'failed to connect to backend']."; do
  over_ssh "$WORDS" "could not reach the hub ($LOST); the commit stays pending: run ctx-promote push orbit when it is reachable" \
    "the hub could not be reached: $LOST"$'\n'"    clears: ctx-promote push orbit"
done
hub_says "notes arrive through requests" "publish: request"
over_ssh "ERROR: $READER" "the host refused the push ($READER); the commit stays pending" "the host refused the push: $READER"
hub_says "notes are pushed again"
git -C "$(clone carol)" config --unset remote.origin.pushurl
as carol retry ctx-promote push orbit > /dev/null 2>&1 || fail "Carol's push failed once GitHub let her push"
nothing_waits carol

# --- Q4, Q5: the host no longer lets Carol into the hub, so what it refuses is the fetch before her push. That reads as
# its refusal too: in the words GitHub and GitLab print over ssh, or in ssh's when the host no longer knows her key.
# GitLab answers in the same frame while a part of it is down, and a jump host refuses a key as the hub's host does:
# through neither can she reach the hub
framed() { # framed <words>: as gitlab-sshd prints an error (GitLab Shell's internal/sshd/session.go)
  local ruler="========================================================================"
  printf 'remote: \nremote: %s\nremote: \nremote: ERROR: %s\n\nremote: \nremote: %s\nremote: ' "$ruler" "$1" "$ruler"
}
UNSEEN="The project you were looking for could not be found or you don't have permission to view it."
SSO="The 'sync' organization has enabled or enforced SAML SSO."
stage carol note "Leavers keep their notes" "A note from a person who lost access stays on their computer."
git -C "$(clone carol)" config remote.origin.url git@host.invalid:sync/orbit.git
RC=0; SSH_SAYS="ERROR: Repository not found." GIT_SSH_COMMAND="$T/ssh-says" as carol "$SES" ctx-promote publish orbit "$WT" main > "$T/carol.out" 2> "$T/carol.err" || RC=$?
[ "$RC" -eq 2 ] || fail "a publish whose fetch GitHub refuses must fail with status 2, got $RC: $(cat "$T/carol.out")"
[ "$(cat "$T/carol.err")" = "ctx-promote: the host refused the push (Repository not found.); the commit stays pending" ] || fail "Carol is not told that GitHub refused the fetch: $(cat "$T/carol.err")"
as carol "$SES" ctx-promote cleanup orbit "$WT" > /dev/null 2>&1
refused_fetch() { # refused_fetch <what the connection prints> <the words Carol is told>
  over_ssh "$1" "the host refused the push ($2); the commit stays pending" \
    "the host refused the push: $2"$'\n'"    clears: ctx-promote push orbit, once the host allows the push"
}
lost_fetch() { # lost_fetch <what the connection prints> <the words Carol is told>
  over_ssh "$1" "could not reach the hub ($2); the commit stays pending: run ctx-promote push orbit when it is reachable" \
    "the hub could not be reached: $2"$'\n'"    clears: ctx-promote push orbit"
}
refused_fetch "ERROR: Repository not found." "Repository not found."
refused_fetch "ERROR: $SSO"$'\n'"To access this repository, you must use the HTTPS remote with a personal access token" "$SSO"
refused_fetch "$(framed "$UNSEEN")" "$UNSEEN"
NO_KEY="git@host.invalid: Permission denied (publickey)."
refused_fetch "$NO_KEY"$'\r' "$NO_KEY"
lost_fetch "ssh: connect to host host.invalid port 22: Operation timed out" "$LOST"
lost_fetch "ERROR: (gcloud.compute.start-iap-tunnel) Error while connecting [4003: 'failed to connect to backend']." "$LOST"
lost_fetch "$(framed "Internal API unreachable")" "Internal API unreachable"
NO_JUMP="carol@jump.invalid: Permission denied (publickey)."
lost_fetch "$NO_JUMP"$'\r\n'"Connection closed by UNKNOWN port 65535"$'\r' "$NO_JUMP"
git -C "$(clone carol)" config remote.origin.url "$URL"
as carol retry ctx-promote push orbit > /dev/null 2>&1 || fail "Carol's push failed once the host let her in again"
nothing_waits carol

# --- Q3, Q4, Q5: GitHub refuses the push with GH006. gh opens the pull request, and GitLab's push options are not sent
host github github; echo opens > "$T/gh"
share carol note "Queues drain oldest first" "A device uploads its oldest queued file first."
requested carol promote-queues-drain-oldest-first "main is protected on this hub's host"
[ "$(sed -n 2p "$T/carol.out")" = "opened pull request https://github.invalid/acme/orbit/pull/7" ] || fail "Carol is not told the pull request gh opened: $(cat "$T/carol.out")"
[ "$(cat "$T/gh.args")" = "[pr]
[create]
[--repo]
[github.invalid/acme/orbit]
[--base]
[main]
[--head]
[$BRANCH]
[--title]
[promote: Queues drain oldest first]
[--body]
[Shared with ctx.

- promote: Queues drain oldest first]" ] || fail "gh was not asked for a pull request of Carol's branch into main: $(cat "$T/gh.args")"
[ ! -s "$T/options" ] || fail "GitLab's push options were sent to GitHub: $(cat "$T/options")"
listed carol "$(clone carol)" "$SHA" "in pull request https://github.invalid/acme/orbit/pull/7 until main holds it" "the pull request merging on the host"
host_merges "$BRANCH"
nothing_waits carol

# Q3, Q5: GitHub refuses with GH013, a ruleset, and gh is signed out. The address that opens the pull request is printed
host github github-rules; echo signed-out > "$T/gh"
share carol note "Parked devices keep their queue" "A parked device keeps its upload queue on disk."
requested carol promote-parked-devices-keep-their-queue "main is protected on this hub's host"
NEWPULL="https://github.invalid/acme/orbit/pull/new/$BRANCH"
[ "$(sed -n 2p "$T/carol.out")" = "no pull request is open yet (gh could not open it: To get started with GitHub CLI, please run: gh auth login): open it at $NEWPULL" ] || fail "Carol is not told the address that opens the pull request: $(cat "$T/carol.out")"
listed carol "$(clone carol)" "$SHA" "on branch $BRANCH, with no pull request open yet" "opening the pull request at $NEWPULL, then its merge"
host_merges "$BRANCH"
nothing_waits carol

# --- Q3, Q5: another host, here in Gitea's words, that takes no push options. The branch name is printed
host plain gitea
share carol note "Sync skips temp files" "Files ending in .tmp are never uploaded."
requested carol promote-sync-skips-temp-files "main is protected on this hub's host"
[ "$(sed -n 2p "$T/carol.out")" = "no request is open yet: open one for that branch on the hub's host" ] || fail "Carol is not told to open a request for her branch: $(cat "$T/carol.out")"
has "$(hub show "$BRANCH:notes/sync-skips-temp-files.md")" "Files ending in .tmp are never uploaded." || fail "Carol's branch does not hold her note on a plain host"
listed carol "$(clone carol)" "$SHA" "on branch $BRANCH, with no request open yet" "opening a request for that branch on the hub's host, then its merge"
host_merges "$BRANCH"
nothing_waits carol

# --- Q1, Q6: Dave registered a checkout of his own. Its unpushed commits go to one branch of his, which his next
# note updates; ctx leaves the checkout as it is
host gitlab gitlab
mkdir -p "$T/dave/.config/ctx" "$T/dave/work"
printf 'hubs:\n    personal:\n        path: ~/.config/ctx/local\n        mode: editable\n        vectors: false\n        format: builtin:ctx-personal\n' > "$T/dave/.config/ctx/hubs.yaml"
as dave setup git clone -q "$URL" "$T/dave/work/orbit"
as dave setup ctx hub add "$URL" --name orbit --editable --path "$T/dave/work/orbit" > /dev/null 2>&1 || fail "Dave could not add his checkout"
as dave setup ctx sync --hub orbit --no-views > /dev/null 2>&1 || true
OWN="$T/dave/work/orbit"
share dave note "Uploads resume after sleep" "An upload resumes where it stopped when the device wakes."
requested dave promote-uploads-resume-after-sleep "main is protected on this hub's host"
MR="$(sed -n 's/^opened merge request //p' "$T/dave.out")"; [ -n "$MR" ] || fail "Dave is not told the merge request: $(cat "$T/dave.out")"
[ "$(git -C "$OWN" rev-parse HEAD)" = "$SHA" ] || fail "ctx moved the commit in Dave's own checkout"
[ "$(git -C "$OWN" symbolic-ref --short HEAD)" = main ] || fail "ctx switched the branch of Dave's own checkout"
listed dave "$OWN" "$SHA" "in merge request $MR until main holds it" "the merge request merging on the host"
FIRST="$BRANCH"
# Q6: Dave works on a branch of his own with nothing to push when ctx syncs in the background. His request is still
# listed, and his next note updates it instead of opening a second one
git -C "$OWN" checkout -q -b drafts --track origin/main
as dave sync ctx sync --hub orbit --no-views > /dev/null 2>&1 || true
listed dave "$OWN" "$SHA" "in merge request $MR until main holds it" "the merge request merging on the host"
git -C "$OWN" checkout -q main
share dave note "Uploads retry on wake" "A failed upload is retried when the device wakes."
[ "$RC" -eq 0 ] || fail "Dave's second note failed: $(cat "$T/dave.err")"
SHA="$(git -C "$OWN" rev-parse HEAD)"
[ "$(cat "$T/dave.out")" = "pushed ${SHA:0:7} to branch $FIRST, not to main: main is protected on this hub's host
merge request $MR holds it now
ctx status lists it until main holds it" ] || fail "Dave is not told his request holds the second note: $(cat "$T/dave.out")"
[ "$(hub rev-parse "$FIRST")" = "$SHA" ] || fail "Dave's branch on the host does not hold his second note"
has "$(as dave check ctx pending)" "orbit: 2 commits in a request" || fail "Dave's pending list does not hold both notes: $(as dave check ctx pending)"
host_merges "$FIRST"
nothing_waits dave
[ "$(git -C "$OWN" rev-parse HEAD)" = "$(hub rev-parse main)" ] || fail "Dave's checkout did not follow the hub after the merge"

# Q6: the host squashed Dave's request. main holds his note, and only he can drop his own copy of it
share dave note "Wake retries are spaced" "Retries after a wake are spaced 30 seconds apart."
requested dave promote-wake-retries-are-spaced "main is protected on this hub's host"
host_merges "$BRANCH" --squash
as dave sync ctx sync --hub orbit --no-views > /dev/null 2>&1 || true
WANT="orbit: 1 commit not pushed"$'\n'"  ${SHA:0:7} promote: Wake retries are spaced"$'\n'"    waits: main holds it since its request merged, and your checkout still holds its own copy"$'\n'"    clears: git pull --rebase in $OWN"$'\n'"$TAKE_BACK"
[ "$(as dave check ctx pending)" = "$WANT" ] || fail "Dave's pending list reads: $(as dave check ctx pending)"
[ "$(git -C "$OWN" rev-parse HEAD)" = "$SHA" ] || fail "ctx rebased Dave's own checkout"
as dave pull git -C "$OWN" pull -q --rebase origin main 2> /dev/null
nothing_waits dave

# Q1: the same where HUB.md asks for requests, so no push to main tells Dave that it moved: his push before his next
# sync opens no second request for a note main holds
hub_says "notes arrive through requests" "publish: request"
as dave pull git -C "$OWN" pull -q --rebase origin main 2> /dev/null
share dave note "Wakes are counted" "The client counts wakes to space its retries."
requested dave promote-wakes-are-counted "this hub's HUB.md says publish: request"
host_merges "$BRANCH" --squash
RC=0; as dave retry ctx-promote push orbit > "$T/dave.out" 2> "$T/dave.err" || RC=$?
[ -z "$(hub for-each-ref refs/heads/ctx/dave/)" ] || fail "Dave's note went to a second branch although main holds it"
[ "$RC" -eq 2 ] || fail "Dave's push after his request merged ends with status $RC: $(cat "$T/dave.out" "$T/dave.err")"
has "$(cat "$T/dave.err")" "main holds these commits since their request merged: run git pull --rebase in $OWN first" || fail "Dave is not told his request merged: $(cat "$T/dave.err")"
as dave pull git -C "$OWN" pull -q --rebase origin main 2> /dev/null
nothing_waits dave

# --- Q7: Carol takes back a note that waits. Every drop shows its text first and changes nothing
hub_says "notes are pushed again"
host gitlab gitlab
state() { # state <person>: everything a drop could change: the hub's branches, the person's refs, the pending list
  hub for-each-ref; git -C "$(clone "$1")" for-each-ref refs/ctx/; as "$1" check ctx pending --json
}
drop() { # drop <person> <commit> [<answer>]: RC is the status; it printed to $T/<person>.out and $T/<person>.err
  RC=0; as "$1" drop ctx-promote drop orbit "${@:2}" > "$T/$1.out" 2> "$T/$1.err" || RC=$?
}
shown() { # shown <person> <commit> <text>…: the drop without an answer shows each text, says that nothing was dropped, and
  # changes nothing
  local p="$1" c="$2" was text; shift 2
  was="$(state "$p")"; drop "$p" "$c"
  [ "$RC" -eq 0 ] || fail "$p's drop does not show the note (status $RC): $(cat "$T/$p.err")"
  for text in "Nothing is dropped" "$@"; do has "$(cat "$T/$p.out")" "$text" || fail "$p's drop does not show '$text': $(cat "$T/$p.out")"; done
  [ "$(state "$p")" = "$was" ] || fail "showing the note changed something: $was"$'\n'"now: $(state "$p")"
}
refused() { # refused <person> <commit> <answer> <why>: the drop fails for that reason, and nothing is dropped
  local was; was="$(state "$1")"; drop "$1" "$2" "$3"
  [ "$RC" -eq 2 ] || fail "$1's drop must fail with status 2, got $RC: $(cat "$T/$1.out" "$T/$1.err")"
  has "$(cat "$T/$1.err")" "$4" || fail "$1 is not told '$4': $(cat "$T/$1.err")"
  [ "$(state "$1")" = "$was" ] || fail "a drop that failed changed something: $was"$'\n'"now: $(state "$1")"
}
dropped() { # dropped <person> <commit> <answer>: the drop succeeds and says so
  drop "$@"
  [ "$RC" -eq 0 ] || fail "$1's drop failed: $(cat "$T/$1.err")"
  has "$(sed -n 1p "$T/$1.out")" "dropped ${2:0:7} (" || fail "$1 is not told the note was dropped: $(cat "$T/$1.out")"
}

# A reviewer closed the request without merging: git shows nothing of that, so the note stays listed until Carol drops it.
# "here" leaves the branch and its request on the host; a push afterwards sends nothing
share carol note "Uploads pause at night" "The client uploads nothing between 1 and 5."
requested carol promote-uploads-pause-at-night "main is protected on this hub's host"
MR="$(sed -n 's/^opened merge request //p' "$T/carol.out")"
as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
listed carol "$(clone carol)" "$SHA" "in merge request $MR until main holds it" "the merge request merging on the host"
shown carol "${SHA:0:7}" "The client uploads nothing between 1 and 5." "waits: in merge request $MR until main holds it" \
  "ctx-promote drop orbit ${SHA:0:7} here" "leaves merge request $MR as it is on the host" \
  "ctx-promote drop orbit ${SHA:0:7} host" "also deletes branch $BRANCH on the host, which closes merge request $MR if it is still open"
refused carol "${SHA:0:7}" yes "the answer is here or host, got: yes"
dropped carol "${SHA:0:7}" here
has "$(cat "$T/carol.out")" "this leaves merge request $MR as it is on the host" || fail "Carol is not told the request stays: $(cat "$T/carol.out")"
[ "$(hub rev-parse "refs/heads/$BRANCH")" = "$SHA" ] || fail "the answer here changed Carol's branch on the host"
nothing_waits carol
: > "$T/pushes"; as carol retry ctx-promote push orbit > /dev/null 2>&1 || fail "a push after the drop failed"
[ ! -s "$T/pushes" ] || fail "a push sent something after the only waiting note was dropped: $(cat "$T/pushes")"
hub update-ref -d "refs/heads/$BRANCH"

# "host" also deletes her branch there, and no other
share bob note "Bob keeps his" "This one stays shared."
requested bob promote-bob-keeps-his "main is protected on this hub's host"; BOBS="$BRANCH"
share carol note "Uploads pause at noon" "The client uploads nothing between 12 and 13."
requested carol promote-uploads-pause-at-noon "main is protected on this hub's host"
MAIN="$(hub rev-parse main)"
# but not while the hub is out of reach, or while the host refuses to change her branch
mv "$REMOTE" "$REMOTE.away"; drop carol "${SHA:0:7}" host; mv "$REMOTE.away" "$REMOTE"
[ "$RC" -eq 2 ] && [[ "$(cat "$T/carol.err")" == "ctx-promote: could not reach the hub ("*"); nothing was dropped"* ]] || fail "a drop that could not reach the hub ends with status $RC: $(cat "$T/carol.err")"
[ -n "$(refs carol request)" ] || fail "a drop that could not reach the hub let go of the note"
# or while the host no longer lets her in, which it says in its own words
git -C "$(clone carol)" config remote.origin.url git@github.invalid:sync/orbit.git
export SSH_SAYS="ERROR: Repository not found." GIT_SSH_COMMAND="$T/ssh-says"
refused carol "${SHA:0:7}" host "ctx-promote: the host refused (Repository not found.); nothing was dropped (ctx-promote drop orbit ${SHA:0:7} here takes it off your list alone)"
unset SSH_SAYS GIT_SSH_COMMAND
git -C "$(clone carol)" config remote.origin.url "$URL"
: > "$T/branches-closed"
refused carol "${SHA:0:7}" host "the host refused the change to branch $BRANCH (GitLab: You are not allowed to push code to this project.); nothing was dropped"
rm "$T/branches-closed"
dropped carol "${SHA:0:7}" host
has "$(cat "$T/carol.out")" "deleted branch $BRANCH on the host, which closes merge request " || fail "Carol is not told her branch was deleted: $(cat "$T/carol.out")"
if hub rev-parse -q --verify "refs/heads/$BRANCH" > /dev/null; then fail "Carol's branch is still on the host"; fi
hub rev-parse -q --verify "refs/heads/$BOBS" > /dev/null || fail "Carol's drop deleted Bob's branch"
[ "$(hub rev-parse main)" = "$MAIN" ] || fail "Carol's drop changed main"
nothing_waits carol
drop bob "$(git -C "$(clone bob)" rev-parse "$(refs bob request | tail -n 1)")" host; [ "$RC" -eq 0 ] || fail "Bob could not drop his note: $(cat "$T/bob.err")"

# A branch that holds a reviewer's commit is never deleted, also when an older git noticed nothing at the last sync
PATH="$T/old-git:$PATH"
share carol note "Uploads pause at dusk" "The client uploads nothing after sunset."
requested carol promote-uploads-pause-at-dusk "main is protected on this hub's host"
reviewer_edits "$BRANCH" notes/uploads-pause-at-dusk.md "Which time zone?"
refused carol "${SHA:0:7}" host "branch $BRANCH is not as ctx left it on the host, so ctx did not touch it; nothing was dropped"
PATH="$NEWER"
as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
shown carol "${SHA:0:7}" "Branch $BRANCH holds a commit somebody else added, so ctx does not delete it: close the merge request on the host"
if has "$(cat "$T/carol.out")" " host"$'\n'; then fail "Carol is offered to delete a branch that holds a reviewer's commit: $(cat "$T/carol.out")"; fi
dropped carol "${SHA:0:7}" here
nothing_waits carol
MAINTAINER=1 maintainer push -q origin ":refs/heads/$BRANCH" 2> /dev/null

# The request merged since Carol's last sync: main holds the note, so there is nothing to take back, and ctx says so
share carol note "Uploads pause at dawn" "The client uploads nothing before sunrise."
requested carol promote-uploads-pause-at-dawn "main is protected on this hub's host"
host_merges "$BRANCH" --squash
drop carol "${SHA:0:7}" host
[ "$RC" -eq 2 ] && has "$(cat "$T/carol.out")" "main already holds its changes" && has "$(cat "$T/carol.err")" "nothing was dropped" ||
  fail "a drop of a merged note ends with status $RC: $(cat "$T/carol.out" "$T/carol.err")"
nothing_waits carol

# Two decisions wait in one request, and each adds a line to timeline.md. Carol takes back the first: her branch keeps
# the second alone, and merging it brings nothing of the first to main
two_decisions() { # two_decisions <title> <slug> <title> <slug>: the host takes no branch at first, so one push sends both
  : > "$T/branches-closed"; share carol decision "$1" "$1."; share carol decision "$3" "$3."; rm "$T/branches-closed"
  RC=0; as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || RC=$?
  requested carol "promote-$(printf '%s' "$2-and-1-more" | cut -c1-32)" "main is protected on this hub's host"
  FIRST="$(hub rev-parse "$BRANCH~1")" MR="$(sed -n 's/^opened merge request //p' "$T/carol.out")"
  [ "$(as carol check ctx pending | sed -n 1p)" = "orbit: 2 commits in a request" ] || fail "the fixture does not hold two notes in one request: $(as carol check ctx pending)"
}
two_decisions "Zones are fixed" zones-are-fixed "Zones are named" zones-are-named
shown carol "${FIRST:0:7}" "Zones are fixed." "also takes it out of branch $BRANCH on the host, which keeps 1 other commit"
dropped carol "${FIRST:0:7}" host
SHA="$(hub rev-parse -q --verify "$BRANCH")" || fail "ctx deleted a branch that holds another note of Carol's"
has "$(cat "$T/carol.out")" "took it out of branch $BRANCH on the host, which now ends in ${SHA:0:7} and keeps 1 other commit" || fail "Carol is not told what became of her branch: $(cat "$T/carol.out")"
[ "$(hub log --format=%s "main..$BRANCH")" = "promote: Zones are named" ] || fail "Carol's branch does not hold the second decision alone: $(hub log --format=%s "main..$BRANCH")"
listed carol "$(clone carol)" "$SHA" "in merge request $MR until main holds it" "the merge request merging on the host"
host_merges "$BRANCH"
if on_hub timeline.md | grep -q "Zones are fixed"; then fail "a line of the note Carol took back reached main: $(on_hub timeline.md)"; fi
on_hub timeline.md | grep -q "Zones are named" || fail "the note Carol kept did not reach main: $(on_hub timeline.md)"
nothing_waits carol
# and with "here", the branch keeps both until ctx next replaces it, which leaves the first out
two_decisions "Gaps are logged" gaps-are-logged "Gaps are counted" gaps-are-counted
dropped carol "${FIRST:0:7}" here
[ "$(hub rev-parse "$BRANCH")" = "$SHA" ] || fail "the answer here changed a branch that holds another note"
[ "$(as carol check ctx pending | sed -n 1,2p)" = "orbit: 1 commit in a request"$'\n'"  ${SHA:0:7} promote: Gaps are counted" ] || fail "Carol's list does not hold the second note alone: $(as carol check ctx pending)"
hub_gets_decision "Peers are ranked" peers-are-ranked
as carol sync ctx sync --hub orbit --no-views > /dev/null 2>&1
as carol retry ctx-promote push orbit > "$T/carol.out" 2> "$T/carol.err" || fail "Carol's push did not refresh her request: $(cat "$T/carol.err")"
[ "$(hub log --format=%s "main..$BRANCH")" = "promote: Gaps are counted" ] || fail "the refreshed branch holds: $(hub log --format=%s "main..$BRANCH")"
host_merges "$BRANCH"
nothing_waits carol

# Notes kept pending. One session committed two, which one ref keeps: the push sends the one Carol did not take back
host gitlab
stage carol note "Peers gossip" "Peers tell each other what they hold."; ONE="$(git -C "$WT" rev-parse HEAD)"
sed 's/Peers gossip/Peers sleep/; s/Peers tell each other what they hold/A peer with no work sleeps/' "$(as carol "$SES" ctx place session)/plan.json" > "$T/plan.json"
cp "$T/plan.json" "$(as carol "$SES" ctx place session)/plan.json"
as carol "$SES" ctx place apply --dir "orbit=$WT" > /dev/null; as carol "$SES" ctx-promote commit orbit "$WT" "promote: Peers sleep" > /dev/null
as carol "$SES" ctx-promote cleanup orbit "$WT" > /dev/null 2>&1
[ "$(refs carol pending | wc -l | tr -d ' ')" = 1 ] || fail "the fixture does not keep both notes in one ref: $(refs carol pending)"
shown carol "${ONE:0:7}" "Peers tell each other what they hold." "takes it off this list, and no push sends it"
if has "$(cat "$T/carol.out")" "${ONE:0:7} host"; then fail "Carol is offered the host for a note that never reached it: $(cat "$T/carol.out")"; fi
refused carol "${ONE:0:7}" host "waits in no request"
dropped carol "${ONE:0:7}" here
[ "$(as carol check ctx pending | sed -n '1p; s/^  [0-9a-f]\{7\} //p')" = "orbit: 1 commit pending"$'\n'"promote: Peers sleep" ] || fail "Carol's list does not hold the second note alone: $(as carol check ctx pending)"
as carol retry ctx-promote push orbit > /dev/null 2> "$T/carol.err" || fail "Carol's push failed: $(cat "$T/carol.err")"
has "$(on_hub notes/peers-sleep.md)" "A peer with no work sleeps." || fail "the note Carol kept did not reach main"
if hub cat-file -e main:notes/peers-gossip.md 2> /dev/null; then fail "the note Carol took back reached main"; fi
nothing_waits carol

# A commit that a later one builds on cannot go first: the later one would be left without the note it edits
stage carol note "Peers vote" "Peers vote on a leader."; ONE="$(git -C "$WT" rev-parse HEAD)"
echo "A vote needs three peers." >> "$WT/notes/peers-vote.md"
as carol "$SES" git -C "$WT" commit -q -am "promote: Votes need three peers"; TWO="$(git -C "$WT" rev-parse HEAD)"
as carol "$SES" ctx-promote cleanup orbit "$WT" > /dev/null 2>&1
shown carol "${ONE:0:7}" "Peers vote on a leader." "${TWO:0:7} promote: Votes need three peers builds on it and waits too: take that one back first"
refused carol "${ONE:0:7}" here "${TWO:0:7} promote: Votes need three peers builds on it and waits too"
shown carol "${TWO:0:7}" "notes/peers-vote.md, changed lines:" "+A vote needs three peers."
dropped carol "${TWO:0:7}" here
dropped carol "${ONE:0:7}" here
nothing_waits carol

# Carol kept her own text of a note while its request's branch went away: no push can update that branch, so the note
# would wait for good. Her drop ends it
host gitlab gitlab
share carol note "Uploads use 4 MB chunks" "Uploads are split into 2 MB chunks." "$(on_hub "$CHUNKS" | sed -n 's/^id: //p')"
requested carol promote-uploads-use-4-mb-chunks "main is protected on this hub's host"
maintainer fetch -q --prune origin; maintainer reset -q --hard origin/main
settles "Uploads are split into 16 MB chunks."; maintainer commit -q -am "promote: Uploads use 4 MB chunks"
MAINTAINER=1 maintainer push -q origin HEAD:main ":refs/heads/$BRANCH" 2> /dev/null
as carol retry ctx-promote push orbit > /dev/null 2>&1 || true
QID="$(as carol check ctx pending | sed -n 's/^    clears: ctx-promote resolve orbit \([^ ]*\) .*/\1/p')"
as carol retry ctx-promote resolve orbit "$QID" top > /dev/null 2>&1 || true
[ "$(refs carol request | wc -l | tr -d ' ')" = 1 ] || fail "the fixture's note no longer waits: $(as carol check ctx pending)"
shown carol "${SHA:0:7}" "$CHUNKS, changed lines:" "+Uploads are split into 2 MB chunks."
dropped carol "${SHA:0:7}" host
has "$(cat "$T/carol.out")" "branch $BRANCH was already gone from the host" || fail "Carol is not told her branch was gone: $(cat "$T/carol.out")"
nothing_waits carol

# Dave's checkout is his own, and ctx takes nothing out of it. It shows the text and the commands, and they do it
as dave pull git -C "$OWN" pull -q --rebase origin main 2> /dev/null
share dave note "Wakes are logged" "Each wake is one line in the log."
requested dave promote-wakes-are-logged "main is protected on this hub's host"
drop dave "${SHA:0:7}" here
[ "$RC" -eq 2 ] && [ "$(git -C "$OWN" rev-parse HEAD)" = "$SHA" ] || fail "ctx took a commit out of Dave's own checkout (status $RC)"
drop dave "${SHA:0:7}"
has "$(cat "$T/dave.out")" "Each wake is one line in the log." || fail "Dave's drop does not show his note: $(cat "$T/dave.out")"
COMMANDS="$(sed -n 's/^  \(git -C .*\)/\1/p' "$T/dave.out")"
[ "$(wc -l <<< "$COMMANDS" | tr -d ' ')" = 2 ] || fail "Dave is not told the two commands: $(cat "$T/dave.out")"
as dave own bash -ec "$COMMANDS" > /dev/null 2>&1 || fail "the commands Dave is told do not run: $COMMANDS"
if hub rev-parse -q --verify "refs/heads/$BRANCH" > /dev/null; then fail "Dave's branch is still on the host"; fi
nothing_waits dave
# With another note of his in the request, the commands take this one out of the branch and leave the other there
share dave note "Naps are logged" "Each nap is one line in the log."; ONE="$(git -C "$OWN" rev-parse HEAD)"
MR="$(sed -n 's/^opened merge request //p' "$T/dave.out")"
share dave note "Dreams are logged" "Each dream is one line in the log."
drop dave "${ONE:0:7}"
COMMANDS="$(sed -n 's/^  \(git -C .*\)/\1/p; s/^  \(ctx-promote push .*\)/\1/p' "$T/dave.out")"
[ "$(wc -l <<< "$COMMANDS" | tr -d ' ')" = 2 ] || fail "Dave is not told the two commands for a request with two notes: $(cat "$T/dave.out")"
as dave own bash -ec "$COMMANDS" > /dev/null 2> "$T/dave.err" || fail "the commands Dave is told do not run: $COMMANDS: $(cat "$T/dave.err")"
BRANCH="$(hub for-each-ref --format='%(refname:short)' refs/heads/ctx/dave/)"
[ "$(hub log --format=%s "main..$BRANCH")" = "promote: Dreams are logged" ] || fail "Dave's branch does not hold the other note alone: $(hub log --format=%s "main..$BRANCH")"
listed dave "$OWN" "$(hub rev-parse "$BRANCH")" "in merge request $MR until main holds it" "the merge request merging on the host"

echo "OK review path"
