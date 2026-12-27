#!/usr/bin/env bash
# One person starts a hub their team shares and a teammate joins it from one line: the goal of ctx hub new. Each has
# a scratch HOME and runs the plugin's own bin/ctx and bin/ctx-promote. A folder of bare repositories stands for the
# host, and the build bin/ctx downloads is the one made here from tools/ctx. Every case tests one point of the goal:
#   N1  ctx hub new asks how notes arrive, at a real terminal, and the hub's setting does what the answer said
#   N2  it makes no repository on a host and pushes nothing; the commands it prints do
#   N3  the README's line joins a teammate, and both see each other's notes
#   N4  the check files make either host run ctx on every change, so a note pushed without ctx is checked: a clean
#       note passes and one that holds a secret fails
#   N5  the check runs the pinned ctx build and nothing else
# The lines the hosts run are read out of the check files and run with the variables each host sets. Whether a real
# host reads the files that way is not tested here.
# ctx is built from tools/ctx, which needs Go, or is the built binary CTX_BIN names. python3 plays the terminal.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$(mktemp -d)"; T="$(cd "$T" && pwd -P)"
trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $1"; exit 1; }
has() { [[ "$1" == *"$2"* ]]; }
sum() { if command -v sha256sum > /dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | awk '{ print $1 }'; }

# --- the plugin, pinned to a build of this source, and the place that serves the build
TAG=ctx-0123456789ab
case "$(uname -m)" in x86_64) ARCH=amd64 ;; *) ARCH=arm64 ;; esac
ASSET="ctx-$(uname -s | tr '[:upper:]' '[:lower:]')-$ARCH"
mkdir -p "$T/plugin/bin" "$T/builds/$TAG" "$T/host" "$T/bin"
if [ -n "${CTX_BIN:-}" ]; then
  cp "$CTX_BIN" "$T/builds/$TAG/$ASSET"
else
  (cd "$HERE/../../tools/ctx" && go build -o "$T/builds/$TAG/$ASSET" .) || fail "could not build tools/ctx: install Go, or set CTX_BIN to a built ctx"
fi
cp "$HERE/../bin/ctx" "$HERE/../bin/ctx-promote" "$T/plugin/bin/"
printf '%s\n%s  %s\n' "$TAG" "$(sum "$T/builds/$TAG/$ASSET")" "$ASSET" > "$T/plugin/bin/ctx.pin"
export CTX_DOWNLOAD_BASE="file://$T/builds"
# gh and glab can make a repository on a host. ctx hub new must call neither (N2).
for tool in gh glab; do printf '#!/bin/sh\necho "%s $*" >> "%s/host-tools.log"\nexit 1\n' "$tool" "$T" > "$T/bin/$tool"; done
chmod +x "$T/bin/"*

export GIT_CONFIG_NOSYSTEM=1
as() { # as <person> <command…>: run it as that person, in their scratch HOME, in the session SES names
  local p="$1"; shift
  (cd "$T/$p" && HOME="$T/$p" CLAUDE_CODE_SESSION_ID="${SES:-setup}" PATH="$T/plugin/bin:$T/bin:$PATH" \
    GIT_AUTHOR_NAME="$p" GIT_AUTHOR_EMAIL="$p@example.com" GIT_COMMITTER_NAME="$p" GIT_COMMITTER_EMAIL="$p@example.com" "$@")
}
for p in alice bob; do
  mkdir -p "$T/$p/.config/ctx"
  printf 'hubs:\n    personal:\n        path: ~/.config/ctx/local\n        mode: editable\n        vectors: false\n        format: builtin:ctx-personal\n' > "$T/$p/.config/ctx/hubs.yaml"
done

# terminal.py <question> <answer> … -- <command…>: run the command at a terminal, type each answer once its question
# shows, print what the terminal showed and exit as the command did. A question that never shows ends it after 60 s.
cat > "$T/terminal.py" <<'EOF_PY'
import os, pty, select, signal, sys
cut = sys.argv.index("--")
turns, command = list(zip(sys.argv[1:cut:2], sys.argv[2:cut:2])), sys.argv[cut + 1:]
pid, tty = pty.fork()
if pid == 0:
    os.execvp(command[0], command)
shown, asked = b"", 0
while True:
    if not select.select([tty], [], [], 60)[0]:
        os.kill(pid, signal.SIGKILL)
        sys.exit("terminal.py: nothing happened for 60 seconds after: " + shown.decode(errors="replace"))
    try:
        got = os.read(tty, 4096)
    except OSError:  # Linux answers so when the command has closed its terminal
        got = b""
    if not got:
        break
    shown += got
    if turns and turns[0][0].encode() in shown[asked:]:
        asked = len(shown)
        os.write(tty, turns.pop(0)[1].encode() + b"\n")
sys.stdout.write(shown.decode().replace("\r\n", "\n"))
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
EOF_PY

note() { # note <person> <hub> <title> <body>: file one confirmed note as the promote skill does. RC is the status of
  # ctx-promote publish, OUT what it printed.
  local p="$1" hub="$2" s wt; N=$((${N:-0} + 1)); SES="$p-$N"
  s="$(as "$p" ctx place session)"
  printf '[{"key":"1","op":"new","target":"","origin":"conversation","copies":[{"hub":"%s","kind":"note","title":"%s","body":"%s"}],"picked":true,"redact":[],"allows":[]}]\n' "$hub" "$3" "$4" > "$s/plan.json"
  wt="$(as "$p" ctx-promote start "$hub")"
  as "$p" ctx place apply --dir "$hub=$wt" > /dev/null
  as "$p" ctx-promote commit "$hub" "$wt" "promote: $3" > /dev/null
  RC=0; OUT="$(as "$p" ctx-promote publish "$hub" "$wt" main 2>&1)" || RC=$?
  as "$p" ctx-promote cleanup "$hub" "$wt" > /dev/null 2>&1
}
finds() { # finds <person> <words> <title>: after a sync, that person's search shows the note
  as "$1" ctx sync --no-views > /dev/null 2>&1
  has "$(as "$1" ctx search "$2")" "$3" || fail "$1 does not find '$3': $(as "$1" ctx search "$2")"
}
commands() { sed -n 's/^     \(git -C .*\)$/\1/p' <<< "$1"; } # the git commands ctx hub new printed

# --- N1, N2: Alice starts the hub. Her folder's name holds a space, as many do.
REPO="$T/host/payments-context.git"
SAID="$(as alice python3 "$T/terminal.py" "payments-context.git: " "file://$REPO" "push or request: " "push" -- ctx hub new "team notes/payments")" || fail "ctx hub new failed: $SAID"
HUB="$T/alice/team notes/payments"
[ -z "$(ls -A "$T/host")" ] || fail "ctx hub new made something on the host: $(ls -A "$T/host")"
[ ! -e "$T/host-tools.log" ] || fail "ctx hub new called a host's own tool: $(cat "$T/host-tools.log")"
[ "$(as alice ctx hub show payments-context --field root)" = "$HUB" ] || fail "the folder is not registered: $(as alice ctx hub list)"
[ "$(as alice ctx hub show payments-context --field mode)" = editable ] || fail "the hub is not editable: $(as alice ctx hub list)"

# N2: a note she files before she shared the hub stays in the folder, and ctx leaves the first push to her
note alice payments-context "Retry a card payment twice" "The bank answers 503 for about a minute after a deploy."
[ "$RC" -eq 2 ] && has "$OUT" "the first push is yours" || fail "a note before the first push: status $RC, $OUT"
[ "$(commands "$SAID" | wc -l | tr -d ' ')" = 2 ] || fail "ctx hub new prints two git commands: $SAID"
git init -q --bare -b main "$REPO" # Alice makes the repository on her host
git -C "$REPO" config uploadpack.allowFilter true
SES=share; as alice sh -ec "$(commands "$SAID")" > /dev/null 2>&1 || fail "the printed commands do not share the hub: $(commands "$SAID")"
[ "$(git -C "$REPO" rev-parse main)" = "$(git -C "$HUB" rev-parse HEAD)" ] || fail "the host does not hold Alice's folder"
[ "$(as alice ctx pending)" = "nothing pending" ] || fail "after the push something still waits: $(as alice ctx pending)"

# --- N3: Bob joins with the first command of the README on the host. Both file a note, and both see both.
JOIN="$(git -C "$REPO" show main:README.md | awk '/^```/ { n++; next } n == 1')"
has "$SAID" "     $JOIN" || fail "the README and ctx hub new name different lines: $JOIN / $SAID"
SES=joins; as bob sh -ec "$JOIN" > "$T/bob.out" 2>&1 || fail "Bob could not join with '$JOIN': $(cat "$T/bob.out")"
finds bob "card payment retry" "Retry a card payment twice"
note bob payments-context "Refunds take three days" "The bank books a refund after three working days."
[ "$RC" -eq 0 ] || fail "Bob's note did not reach the hub: $OUT"
finds alice "refund days" "Refunds take three days"
note alice payments-context "Statements close on the 28th" "A payment after the 28th shows on the next statement."
[ "$RC" -eq 0 ] || fail "Alice's note did not reach the hub: $OUT"
finds bob "statement close" "Statements close on the 28th"

# --- N4: each host checks out what was pushed and runs its file's line
GITLAB="$(git -C "$REPO" show main:.gitlab-ci.yml | sed -n 's/^    - \(sh .*\)$/\1/p')"
GITHUB="$(git -C "$REPO" show main:.github/workflows/check-notes.yml | sed -n 's/^      - run: //p')"
[ -n "$GITLAB" ] && [ -n "$GITHUB" ] || fail "no line to run: GitLab '$GITLAB', GitHub '$GITHUB'"
runner() { # runner <checkout> <line> <variable=value…>: run a host's line there. RC is its status, OUT what it printed.
  local co="$1" line="$2"; shift 2; mkdir -p "$T/runner"
  RC=0; OUT="$(cd "$co" && env HOME="$T/runner" "$@" sh -ec "$line" 2>&1)" || RC=$?
}
checkout() { rm -rf "$T/co"; git clone -q "$REPO" "$T/co" 2> /dev/null; [ -z "${1:-}" ] || git -C "$T/co" checkout -q --detach "$1"; }
ZERO=0000000000000000000000000000000000000000 # what both hosts send as the commit before a new branch
checkout
runner "$T/co" "$GITLAB" "CI_COMMIT_BEFORE_SHA=$ZERO"
[ "$RC" -eq 0 ] && has "$OUT" "checked every commit" || fail "GitLab's check of the first push: status $RC, $OUT"
runner "$T/co" "$GITHUB" "BASE=$(git -C "$REPO" rev-parse main~1)"
[ "$RC" -eq 0 ] && has "$OUT" "checked the commits since" || fail "GitHub's check of a clean note: status $RC, $OUT"

# Bob pushes a note with plain git, past ctx. The token is invented here, in parts, so this file holds none.
TOKEN="gh""p_$(printf 'q7Zt2LmX9cRv4KsB8nYw3HdF6jPa1GuE5oTi')"
GOOD="$(git -C "$REPO" rev-parse main)"
git clone -q "$REPO" "$T/bob/plain" 2> /dev/null
printf -- '---\ntitle: Deploy the payments service\n---\nexport GITHUB_TOKEN=%s\n' "$TOKEN" > "$T/bob/plain/notes/deploy-payments.md"
as bob git -C plain add notes; as bob git -C plain commit -q -m "add the deploy note"
as bob git -C plain push -q origin HEAD:refs/heads/deploy-note
caught() { # caught <which check>: it failed over that note, and its log does not hold the secret
  [ "$RC" -eq 1 ] && has "$OUT" "notes/deploy-payments.md" && has "$OUT" "secret (github-pat)" || fail "$1 let a secret through: status $RC, $OUT"
  ! has "$OUT" "$TOKEN" || fail "$1 printed the secret into its log: $OUT"
}
checkout origin/deploy-note
runner "$T/co" "$GITLAB" "CI_MERGE_REQUEST_DIFF_BASE_SHA=$GOOD" "CI_COMMIT_BEFORE_SHA=$ZERO"; caught "GitLab's check of a merge request"
checkout origin/main # GitHub checks a pull request out as its merge into the target
as bob git -C "$T/co" merge -q --no-ff -m "Merge the request into main" origin/deploy-note
runner "$T/co" "$GITHUB" "BASE=HEAD^1"; caught "GitHub's check of a pull request"
as bob git -C plain push -q origin HEAD:main
checkout
runner "$T/co" "$GITLAB" "CI_COMMIT_BEFORE_SHA=$GOOD"; caught "GitLab's check of a push to main"
runner "$T/co" "$GITHUB" "BASE=$GOOD"; caught "GitHub's check of a push to main"

# --- N5: a download that is not the pinned build is never run, and the check fails instead of passing
mkdir -p "$T/other/$TAG"; printf '#!/bin/sh\necho "another program ran"\n' > "$T/other/$TAG/$ASSET"
runner "$T/co" "$GITLAB" "CI_COMMIT_BEFORE_SHA=$GOOD" "CTX_DOWNLOAD_BASE=file://$T/other"
[ "$RC" -eq 2 ] && has "$OUT" "does not match its checksum" && ! has "$OUT" "another program ran" || fail "a tampered build: status $RC, $OUT"
runner "$T/co" "$GITLAB" "CI_COMMIT_BEFORE_SHA=$GOOD" "CTX_DOWNLOAD_BASE=file://$T/nowhere"
[ "$RC" -eq 2 ] && has "$OUT" "could not download" || fail "a build that cannot be fetched: status $RC, $OUT"

# --- N1: the other answer. The host would take a push to main, and the note still waits in a request.
REPO="$T/host/reviewed-context.git"
SAID="$(as alice python3 "$T/terminal.py" "payments-context.git: " "file://$REPO" "push or request: " "request" -- ctx hub new reviewed)" || fail "ctx hub new failed: $SAID"
git init -q --bare -b main "$REPO"
SES=share; as alice sh -ec "$(commands "$SAID")" > /dev/null 2>&1 || fail "the printed commands do not share the hub: $(commands "$SAID")"
FIRST="$(git -C "$REPO" rev-parse main)"
note alice reviewed-context "Chargebacks need the receipt" "The bank asks for the receipt within seven days."
[ "$RC" -eq 0 ] && has "$OUT" "to branch ctx/alice/" || fail "a hub that takes requests: status $RC, $OUT"
[ "$(git -C "$REPO" rev-parse main)" = "$FIRST" ] || fail "a note went straight to main of a hub that takes requests"

echo "OK hub new"
