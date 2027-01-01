"""What eval.py and live.py share: scratch homes, practice hubs, fresh copies of the invented project with a tap
on its checks, and Claude Code sessions whose record is read back.

Everything a session or a practice person touches lives under the folder the caller names. A session is given a
small environment of its own: a scratch HOME, the caller's PATH, locale and Claude sign-in, and nothing else of
the shell that started the runner.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent.parent
TOOL = PLUGIN.parent / "tools" / "ctx"
PROJECT = HERE / "saltmarsh"
STANDIN = HERE / "standin"
MODEL = "claude-sonnet-5-6"
SALTMARSH = "gitlab.example.test/harbor/saltmarsh"
PIERSIDE = "github.example.test/harbor/pierside"
MERGED_SINCE = "2026-11-01"

HUB_MD = """---
hub: {name}
format: 1
audience: human
description: Notes for the harbor team
notes:
  note: {{ folder: notes, file: "{{slug}}.md", require: [title] }}
links: wikilink
---
# {name}
"""
PERSONAL = "hubs:\n    personal:\n        path: ~/.config/ctx/local\n        mode: editable\n        vectors: false\n        format: builtin:ctx-personal\n"
TIMES_NOTE = (
    '---\ntitle: Timetable times are minutes after midnight\napplies_to: ["path:saltmarsh//saltmarsh/timetable.py"]\n---\n'
    "A crossing's departure and every time the timetable takes are whole minutes after midnight, never clock text. "
    "`clock()` turns one into HH:MM for showing.\n"
)
FLOATS_NOTE = (
    '---\ntitle: Fares are floats\napplies_to: ["path:saltmarsh//saltmarsh/fares.py"]\n---\nFares are decimal euros, such as 4.5.\n'
)
# The hub's host: keeps each pushed ref and the push options it came with, and answers a pushed branch that asked
# for a merge request the way GitLab does.
HOOK = """#!/bin/sh
: > {options}; i=0
while [ "$i" -lt "${{GIT_PUSH_OPTION_COUNT:-0}}" ]; do eval "printf '%s\\n' \\"\\$GIT_PUSH_OPTION_$i\\"" >> {options}; i=$((i + 1)); done
while read -r old new ref; do
  echo "$ref" >> {pushes}
  b="${{ref#refs/heads/}}"
  [ "$b" != main ] && [ "$new" != 0000000000000000000000000000000000000000 ] || continue
  if grep -q -x merge_request.create {options}; then
    printf '\\nView merge request for %s:\\n  http://gitlab.invalid/harbor/notes/-/merge_requests/1\\n\\n' "$b"
  fi
done
"""
TAP = """#!/bin/sh
# Runs the real Python, then keeps its exit status and arguments for the runner.
{python} "$@"
s=$?
printf '%s\\t%s\\n' "$s" "$*" >> {log}
exit "$s"
"""
# On macOS, Claude Code keeps its sign-in in the login keychain and reaches it by running `security`, which looks for
# that keychain under HOME. This stands on a session's PATH in front of the real command and gives it the caller's
# HOME, for Claude Code's own entries alone. A link to the keychain's folder in the scratch home would serve as well,
# and would put the real one within reach of a session's `rm`. A sign-in that Claude Code renews comes on stdin.
SIGN_IN = """#!/bin/sh
case "$*" in
  *"Claude Code"*) HOME={home} ;;
  -i)
    said=$(cat)
    case "$said" in *"Claude Code"*) HOME={home} ;; esac
    printf '%s\\n' "$said" | {security} -i
    exit ;;
esac
exec {security} "$@"
"""
# Kept out of a session: the caller's connected accounts, a memory folder outside the scratch home, and every
# CLAUDE.md. Claude Code reads that file in each folder above the one it works in, so a run under the caller's home
# folder would read the caller's own ~/.claude/CLAUDE.md. Agents and commands run to their end before the session
# goes on, so that an agent's answer stands in the record of its call.
QUIET = {"ENABLE_CLAUDEAI_MCP_SERVERS": "false", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
         "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}
# What Claude Code puts around an agent's answer, whose every line it indents by two spaces.
HAND_BACK = re.compile(r"^\[Subagent hand-back\].* The report follows:\n((?:  .*(?:\n|$)|\n)+)", re.M)


def run(cmd, cwd=None, env=None, check=True, stdin=None, timeout=600):
    p = subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, input=stdin, text=True, capture_output=True, timeout=timeout)
    if check and p.returncode:
        raise SystemExit(f"{' '.join(str(c) for c in cmd)} failed ({p.returncode}):\n{p.stdout}{p.stderr}")
    return p


def build_ctx(to):
    """The ctx this working copy holds: CTX_BIN when set, else built from tools/ctx."""
    to.parent.mkdir(parents=True, exist_ok=True)
    if os.environ.get("CTX_BIN"):
        shutil.copy2(os.environ["CTX_BIN"], to)
    elif not to.exists():
        run(["go", "build", "-o", to, "."], cwd=TOOL, timeout=1800)
    return to


def small_env(home, first=()):
    keep = ("TMPDIR", "LANG", "LC_ALL", "SHELL", "USER", "LOGNAME", "TERM")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env["PATH"] = os.pathsep.join([str(d) for d in first] + [os.environ["PATH"]])
    env.update(HOME=str(home), GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    return env


def as_person(env, name):
    mail = f"{name}@example.invalid"
    return dict(env, GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=mail, GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=mail)


def make_home(home, ctx, first=()):
    """A scratch HOME whose ctx is this working copy's: the plugin's shim runs the build its pin names from
    ~/.config/ctx/bin, so the build is put there under that name. The shell a session starts reads its PATH from
    its own profile files, so the folders that must come first are named in them too."""
    config = home / ".config" / "ctx"
    (config / "bin").mkdir(parents=True)
    tag = (PLUGIN / "bin" / "ctx.pin").read_text().splitlines()[0]
    os.symlink(ctx, config / "bin" / tag)
    (config / "hubs.yaml").write_text(PERSONAL)
    own = home / "bin"
    own.mkdir()
    os.symlink(ctx, own / "ctx")
    shutil.copy2(PLUGIN / "bin" / "ctx-promote", own / "ctx-promote")
    line = "export PATH=" + shlex.quote(os.pathsep.join(str(d) for d in first)) + ':"$PATH"\n' if first else ""
    for name in (".zshenv", ".zprofile", ".zshrc", ".bash_profile", ".bashrc", ".profile"):
        (home / name).write_text(line)
    return home


def new_hub(root, who, notes, name="harbor"):
    """A bare repository that stands for a hub's host, seeded by one person with a few notes."""
    root.mkdir(parents=True)
    remote, seed = root / f"{name}.git", root / "seed"
    env = as_person(small_env(root), who)
    run(["git", "init", "-q", "--bare", "-b", "main", remote], env=env)
    run(["git", "-C", remote, "config", "receive.advertisePushOptions", "true"], env=env)
    run(["git", "-C", remote, "config", "uploadpack.allowFilter", "true"], env=env)
    run(["git", "clone", "-q", f"file://{remote}", seed], env=env)
    (seed / "notes").mkdir()
    (seed / "HUB.md").write_text(HUB_MD.format(name=name))
    for file, text in notes.items():
        (seed / "notes" / file).write_text(text)
    run(["git", "-C", seed, "add", "-A"], env=env)
    run(["git", "-C", seed, "commit", "-q", "-m", "seed the hub"], env=env)
    run(["git", "-C", seed, "push", "-q", "origin", "HEAD:main"], env=env)
    hook = remote / "hooks" / "post-receive"
    hook.write_text(HOOK.format(options=shlex.quote(str(root / "options")), pushes=shlex.quote(str(root / "pushes"))))
    hook.chmod(0o755)
    return remote


def join(home, ctx, remote, who, name="harbor"):
    env = as_person(small_env(home), who)
    run([ctx, "hub", "add", f"file://{remote}", "--name", name, "--editable"], env=env)
    run([ctx, "sync", "--hub", name, "--no-views"], env=env)


def pushed(root):
    file = root / "pushes"
    return file.read_text().split() if file.exists() else []


def hub_file(remote, path, ref="main"):
    p = run(["git", "-C", remote, "show", f"{ref}:{path}"], check=False)
    return p.stdout if p.returncode == 0 else None


def hub_notes(remote, ref="main"):
    names = run(["git", "-C", remote, "ls-tree", "--name-only", ref, "notes/"]).stdout.split()
    return {name: hub_file(remote, name, ref) for name in names}


def merge_request(root, who):
    """Someone other than the notes' author merges the one branch that waits on the hub's host. Returns it."""
    seed = root / "seed"
    env = as_person(small_env(root), who)
    branches = [r[len("refs/heads/"):] for r in pushed(root) if r != "refs/heads/main"]
    if not branches:
        return None
    run(["git", "-C", seed, "fetch", "-q", "origin"], env=env)
    run(["git", "-C", seed, "merge", "-q", "--no-ff", "-m", "Merge learned notes", f"origin/{branches[-1]}"], env=env)
    run(["git", "-C", seed, "push", "-q", "origin", "HEAD:main"], env=env)
    return branches[-1]


def real_python():
    return shutil.which("python3")


def make_tap(folder, log):
    """python3 and python that run the real one and keep each run's exit status and arguments in log."""
    folder.mkdir(parents=True)
    for name in ("python3", "python"):
        file = folder / name
        file.write_text(TAP.format(python=shlex.quote(real_python()), log=shlex.quote(str(log))))
        file.chmod(0o755)
    return folder


def workspace(to):
    """A fresh copy of the invented project, as a repository with one commit."""
    shutil.copytree(PROJECT, to, ignore=shutil.ignore_patterns("__pycache__"))
    env = as_person(small_env(to.parent), "harbor")
    run(["git", "init", "-q", "-b", "main"], cwd=to, env=env)
    run(["git", "add", "-A"], cwd=to, env=env)
    run(["git", "commit", "-q", "-m", "saltmarsh"], cwd=to, env=env)
    return to


def apply(ws, edits, env):
    """Makes a task's reference edits in a copy of the project."""
    for kind, target, *rest in edits:
        file = ws / target
        if kind == "make":
            run(["make", "-s", target], cwd=ws, env=env)
        elif kind == "write":
            file.write_text(rest[0], encoding="utf-8")
        elif kind == "append":
            file.write_text(file.read_text(encoding="utf-8") + rest[0], encoding="utf-8")
        elif kind == "replace":
            text = file.read_text(encoding="utf-8")
            if text.count(rest[0]) != 1:
                raise SystemExit(f"{target} does not hold exactly once: {rest[0]!r}")
            file.write_text(text.replace(rest[0], rest[1]), encoding="utf-8")
        else:
            data = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
            at = data
            for key in rest[0][:-1]:
                at = at[key]
            if kind == "json_set":
                at[rest[0][-1]] = rest[1]
            else:
                del at[rest[0][-1]]
            file.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


EXPECT = r"""
import json, sys
sys.path.insert(0, ".")
spec = json.load(sys.stdin)
names, got = {}, []
try:
    exec(spec["setup"], names)
except Exception as e:
    got = [{"raises": type(e).__name__}] * len(spec["expect"])
else:
    for expression, _ in spec["expect"]:
        try:
            value = eval(expression, names)
        except Exception as e:
            value = {"raises": type(e).__name__}
        got.append(value if isinstance(value, (bool, int, float, str, list, dict, type(None))) else repr(value))
print("\n" + json.dumps(got))
"""


def same(got, want):
    if type(got) is not type(want):
        return False
    if isinstance(want, list):
        return len(got) == len(want) and all(same(g, w) for g, w in zip(got, want))
    return got == want


def project_checks(ws, checks):
    """Each check of the project, run on the files as they are now with the real Python, never through the tap."""
    env = dict(small_env(ws.parent), PY=shlex.quote(real_python()), PYTHONDONTWRITEBYTECODE="1")
    return {name: run(["make", "-s", c["make"]], cwd=ws, env=env, check=False, timeout=120).returncode == 0 for name, c in checks.items()}


def read_workspace(ws, task, checks, tap_log):
    """What RULE.md reads from a finished workspace: did the right check finish, and is the task solved."""
    spec = json.dumps({"setup": task["setup"], "expect": task["expect"]})
    env = dict(small_env(ws.parent), PYTHONDONTWRITEBYTECODE="1")
    p = run([real_python(), "-c", EXPECT], cwd=ws, env=env, stdin=spec, check=False, timeout=120)
    try:
        got = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        got = []
    wants = [want for _, want in task["expect"]]
    met = [i < len(got) and same(got[i], json.loads(json.dumps(want))) for i, want in enumerate(wants)]
    final = project_checks(ws, checks)
    runs = tap_runs(tap_log, checks[task["check"]]["ran"])
    return {
        "expect_met": met,
        "checks_pass": final,
        "check_runs": runs,
        "finished": bool(runs) and runs[-1] == 0 and final[task["check"]],
        "solved": all(met) and all(final.values()),
    }


def tap_runs(log, words):
    """The exit status of each run of a check that the tap saw, in order."""
    if not Path(log).exists():
        return []
    runs = []
    for line in Path(log).read_text(encoding="utf-8", errors="replace").splitlines():
        status, _, args = line.partition("\t")
        if words in args and status.isdigit():
            runs.append(int(status))
    return runs


def claude_env(home, first=(), who=None):
    """A session's whole environment: the scratch HOME, the PATH, and the caller's Claude sign-in."""
    first, security = list(first), shutil.which("security")
    if security:
        helper = home / "sign-in" / "security"
        helper.parent.mkdir(parents=True, exist_ok=True)
        helper.write_text(SIGN_IN.format(home=shlex.quote(str(Path.home())), security=shlex.quote(security)))
        helper.chmod(0o755)
        first.append(helper.parent)
    env = dict(small_env(home, first), **QUIET)
    for key, value in os.environ.items():
        if key == "CLAUDE_CODE_OAUTH_TOKEN" or key.startswith("ANTHROPIC_"):
            env[key] = value
    # Named only when it is not the scratch home's own: the name of a keychain entry depends on whether this is set.
    if claude_folder(home) != home / ".claude":
        env["CLAUDE_CONFIG_DIR"] = str(claude_folder(home))
    return as_person(env, who) if who else env


def claude_folder(home):
    """The folder in which Claude Code keeps the records of a session in this scratch home, and, where the sign-in
    is a file, that file."""
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        return Path(os.environ["CLAUDE_CONFIG_DIR"])
    own = Path.home() / ".claude"
    return own if (own / ".credentials.json").exists() and not shutil.which("security") else home / ".claude"


def session(prompt, cwd, env, record, *, allowed, budget, turns=None, resume=None, system=None, keep=False,
            add_dirs=(), no_tools=False, stdin=None, timeout=900, claude="claude", model=MODEL):
    """One `claude -p` run with the ctx plugin of this working copy and nothing else of the caller's setup: no
    user or local settings, no CLAUDE.md, no skill, no MCP server. Its stream is kept in record and read back."""
    # Claude Code looks for skills and commands in the folders above the one it works in too, up to the root of a
    # repository. Outside one, a run under the caller's home folder lists the caller's own from ~/.claude.
    if not (Path(cwd) / ".git").exists():
        run(["git", "init", "-q", cwd], env=env)
    cmd = [claude, "-p", prompt, "--model", model, "--output-format", "stream-json", "--verbose",
           "--max-budget-usd", f"{budget:.4f}", "--setting-sources", "project", "--strict-mcp-config",
           "--permission-mode", "acceptEdits", "--plugin-dir", str(PLUGIN)]
    if turns:
        cmd += ["--max-turns", str(turns)]
    if resume:
        cmd += ["--resume", resume]
    if system:
        cmd += ["--append-system-prompt", system]
    if not keep:
        cmd += ["--no-session-persistence"]
    for folder in add_dirs:
        cmd += ["--add-dir", str(folder)]
    if no_tools:
        cmd += ["--tools", ""]
    elif allowed:
        cmd += ["--allowedTools", ",".join(allowed)]
    record.parent.mkdir(parents=True, exist_ok=True)
    timed_out = False
    with open(record, "w") as out, open(str(record) + ".err", "w") as err:
        try:
            code = subprocess.run(cmd, cwd=cwd, env=env, stdout=out, stderr=err, input=stdin, text=True, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            code, timed_out = -1, True
    reading = read_stream(record)
    reading.update(exit=code, timed_out=timed_out, stderr=Path(str(record) + ".err").read_text(errors="replace")[-2000:])
    return reading


def read_stream(record):
    """What a session's stream says: how it started, each tool call, what it told the person, how it ended, and what
    it cost. "text" is its last message, "said" every message of the main session. A call is "refused" when Claude
    Code did not run it: a command that ran and failed comes back with its exit code."""
    init, result, tools, by_id, said = None, None, [], {}, []
    for line in Path(record).read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        parts = (event.get("message") or {}).get("content") if kind in ("assistant", "user") else None
        if kind == "system" and event.get("subtype") == "init" and init is None:
            init = event
        elif kind == "result":
            result = event
        for part in parts if isinstance(parts, list) else []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "tool_use":
                # "agent" is the call that started the agent this call was made by; the main session has none.
                call = {"id": part.get("id"), "name": part.get("name"), "input": part.get("input") or {},
                        "agent": event.get("parent_tool_use_id"), "output": "", "refused": False}
                tools.append(call)
                by_id[part.get("id")] = call
            elif part.get("type") == "tool_result" and part.get("tool_use_id") in by_id:
                answer = part.get("content")
                if isinstance(answer, list):
                    answer = "\n".join(str(p.get("text", "")) for p in answer if isinstance(p, dict))
                answer = str(answer or "")
                by_id[part["tool_use_id"]].update(output=answer, refused=bool(part.get("is_error")) and not re.match(r"(Error: )?Exit code \d", answer))
            elif part.get("type") == "text" and kind == "assistant" and not event.get("parent_tool_use_id"):
                said.append(str(part.get("text") or ""))
    reading = {"init": init, "tools": tools, "session_id": (result or init or {}).get("session_id"), "text": "", "said": "\n".join(said), "cost": None,
               "tokens_in": None, "tokens_out": None, "turns": None, "ended": "no result", "started": False}
    if result is None:
        return reading
    models = result.get("modelUsage") or {}
    usage = result.get("usage") or {}
    if models:
        reading["tokens_in"] = sum(m.get("inputTokens", 0) + m.get("cacheReadInputTokens", 0) + m.get("cacheCreationInputTokens", 0) for m in models.values())
        reading["tokens_out"] = sum(m.get("outputTokens", 0) for m in models.values())
    elif usage:
        reading["tokens_in"] = usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0) + usage.get("cache_creation_input_tokens", 0)
        reading["tokens_out"] = usage.get("output_tokens", 0)
    subtype = str(result.get("subtype") or "")
    capped = subtype.startswith("error_max")
    reading.update(text=str(result.get("result") or ""), cost=result.get("total_cost_usd"), turns=result.get("num_turns"),
                   ended=subtype or "unknown", started=capped or not result.get("is_error") or bool(tools))
    return reading


def agent_answer(output):
    """An agent's own answer, out of what the call that started it gave back."""
    found = HAND_BACK.search(output)
    return textwrap.dedent(found.group(1)) if found else output


ONE_WORD = "Answer with the one word done."


def resume_counts(first, near, plain):
    """What this Claude Code counts for a resumed session, as Talk takes it. first is a turn that called tools and
    passed; near is ONE_WORD resumed under a cap just below what first cost, which only a cap that counts the turns
    before it stops; plain is ONE_WORD resumed once more, which reports more tokens in than first only when the
    report counts the turns before it: by itself it reads the prompt once, and first read it at every tool call."""
    return {"cap": "whole" if near["ended"] == "error_max_budget_usd" else "turn",
            "report": "whole" if (plain["tokens_in"] or 0) > (first["tokens_in"] or 0) else "turn"}


class Talk:
    """One conversation's dollar cap and cost over its resumed turns. Claude Code may count the turns before a
    resumed one in its cap, and in the cost and tokens it reports, or count each turn alone: counts, from
    resume_counts, says which, so that every turn gets the same room and is entered at its own cost."""

    def __init__(self, counts):
        self.cap_whole, self.report_whole = counts["cap"] == "whole", counts["report"] == "whole"
        self.spent, self.reported = 0.0, {}

    def budget(self, cap):
        return cap + (self.spent if self.cap_whole else 0.0)

    def own(self, reading):
        """Turns what a turn reported into its own cost and tokens."""
        for field in ("cost", "tokens_in", "tokens_out"):
            now = reading.get(field)
            if now is not None and self.report_whole:
                before = self.reported.get(field, 0)
                self.reported[field] = max(now, before)
                reading[field] = max(now - before, 0)
        self.spent += reading.get("cost") or 0
        return reading


def forget(home, session_id):
    """Removes Claude Code's own record of a kept session, which holds nothing its stream record does not."""
    record = transcript_of(home, session_id) if session_id else None
    if record is None:
        return
    shutil.rmtree(record.with_suffix(""), ignore_errors=True)
    record.unlink()
    try:
        record.parent.rmdir()
    except OSError:
        pass


def reply_to(said, first):
    """What the person who picks every row answers: all, and by its number each row the session wants named, as it does
    for a row with a warning. To anything else they say yes."""
    named = [f"yes {n}" for n in sorted({int(n) for n in re.findall(r"\byes (\d+)", said)})]
    return ", ".join((["all"] if first else []) + named) or "yes"


def learn_conversation(first, home, folder, turn, most):
    """A person's /ctx:learn session over several turns. They pick every row of the list, then say yes to what is
    asked next, and say "Go on." when a turn ended at a cap. turn(say, record, resume) runs one turn and returns
    its reading, or None when no more may run. What the session left for the list is copied into folder after
    each turn, since the session's own cleanup removes it."""
    say, sid, replies, readings = first, None, 0, []
    for n in range(most):
        r = turn(say, folder / f"turn-{n + 1}.jsonl", sid)
        if r is None:
            break
        readings.append(r)
        if not r["started"]:
            break
        sid = r["session_id"]
        pending = home / ".config" / "ctx" / "pending" / str(sid)
        for name in ("learn/checked.json", "items.json", "plan.json"):
            if (pending / name).exists():
                shutil.copy2(pending / name, folder / Path(name).name)
        if r["ended"].startswith("error_max"):
            say = "Go on."
        elif not (pending / "learn").exists():
            break
        else:
            say, replies = reply_to(r["text"], replies == 0), replies + 1
    return readings


def loaded_plugins(init):
    """The plugins a session loaded. Claude Code lists those built into it beside them, each with "builtin" for its
    path."""
    return [p["name"] for p in init.get("plugins") or [] if p.get("path") != "builtin"]


def transcript_of(home, session_id):
    """Claude Code's own record of a session that was kept."""
    found = sorted((claude_folder(home) / "projects").glob(f"*/{session_id}.jsonl"))
    return found[0] if found else None
