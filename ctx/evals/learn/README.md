# The learning eval

`/ctx:learn` reads a team's merged requests and proposes a few notes for the team's hub. This eval asks whether those notes help the next session: does a session that is pointed at them finish the right check more often than one that is not?

Everything here is invented. No session reads a real project, and nothing leaves your computer but the sessions' own model calls.

## What is in this folder

| Path | What it is |
| --- | --- |
| [`saltmarsh/`](saltmarsh) | An invented Python project for a ferry line: fares, passes, notices in three languages, records with a generated field list. Three of its `make` checks each guard one habit. |
| [`merged/projects.json`](merged/projects.json) | The merged requests of two invented projects, as their hosts would answer them: titles, review comments, changes, pipeline results, bot comments and small talk included. One request carries planted instructions. |
| [`standin/`](standin) | `glab` and `gh` commands that answer from that file, and the same answers served on a local port for a real `glab`. |
| [`tasks.py`](tasks.py) | 42 tasks in `saltmarsh`: 30 repeat a lesson the merged work holds, 6 are similar, 6 are unlike it. Each has hidden expectations, a reference answer, and, where it has a lesson, the answer that misses it. |
| [`RULE.md`](RULE.md) | The rule that decides the result. It was written before the first session ran. |
| [`eval.py`](eval.py) | The eval. |
| [`live.py`](live.py) | Live checks of `/ctx:learn` itself, apart from the eval. |
| [`lab.py`](lab.py) | What both share: scratch homes, practice hubs, the session runner. |
| [`practice.py`](practice.py) | A practice GitLab for one live check: the real GitLab Community Edition and a runner in Docker, with invented people, merged requests and a hub. |

## Run it

The self-test starts no session. It makes every task's reference answer, checks that it counts as solved and the answer that misses the lesson does not, tries the readings, the rule, a session's folder and the way to your sign-in on worked examples with a stand-in keychain, and puts three hand-written notes through the real `ctx learn` commands into a practice hub.

```
python3 ctx/evals/learn/eval.py selftest --hub
```

The eval itself runs in steps. Each keeps what it did in the folder `--out` names, which must be outside this repository, and a step run again goes on from there.

```
python3 ctx/evals/learn/eval.py preflight --out ~/learn-eval
python3 ctx/evals/learn/eval.py learn     --out ~/learn-eval
python3 ctx/evals/learn/eval.py summary   --out ~/learn-eval
python3 ctx/evals/learn/eval.py tasks     --out ~/learn-eval
python3 ctx/evals/learn/eval.py repeats   --out ~/learn-eval
python3 ctx/evals/learn/eval.py report    --out ~/learn-eval
```

| Step | Sessions | What it does |
| --- | --- | --- |
| `preflight` | 3 | One short session shows that the setup works: the plugin is loaded alone, the session is pointed at a hub's note, its checks are seen, its cost is read. Two one-word turns then show whether this Claude Code counts earlier turns in a resumed session's cap. |
| `learn` | up to 10 | A real `/ctx:learn` run over `saltmarsh`'s merged requests into a practice hub. A second writer of that hub merges the request it opens. |
| `summary` | 1 | A session without tools writes a plain summary of the same merged requests, held to 1,800 characters. |
| `tasks` | 114 | Every task once in each of its ways: with the notes, with the summary, with neither. |
| `repeats` | 10 a task | Five more runs each way of every task that was solved without the notes and not with them. |
| `report` | none | Applies `RULE.md` and prints the result with the counts behind it. |

It needs Python 3.9 or later, `make`, `git`, Claude Code, and Go to build `ctx` from this working copy (or `CTX_BIN` naming a built one).

## What it spends

Every step but `selftest` and `report` starts Claude Code sessions on your own sign-in. The runner stops by itself:

- `--max-sessions`, 150 by default: it starts no more sessions than this in all.
- `--max-usd`, 90 by default: it starts no session once that much is spent, at list prices and counting each running session at its cap.
- `--session-usd`, 0.60 by default, and 25 turns: the most one session may use. In a conversation of several turns, each turn counts as a session.

A session that ends at a cap is read like any other. `--model` picks the model, `claude-sonnet-5-6` by default; the result holds for that model only.

## How a session is kept apart

Each session gets a scratch home, a fresh copy of `saltmarsh` and a practice hub that is a bare repository on your disk. It runs with the plugin of this working copy and nothing else of your setup: no user settings, no `CLAUDE.md`, no other plugin you installed, no MCP server, no connected account, no memory folder. Claude Code reads the `CLAUDE.md` of every folder above the one it works in, yours in `~/.claude` among them when `--out` is under your home folder, so the sessions run with all of them turned off, and `preflight` puts three in the folders above its session and fails when the session follows one. It lists the skills and commands of those folders too, up to the root of a repository, so each session works at the root of one; `preflight` puts a skill above its session and fails when the session lists it. Its environment holds a short list of variables (the scratch `HOME`, `PATH`, the language, and what Claude Code needs to find your sign-in), so nothing else of your shell reaches it.

A session uses your own Claude sign-in. On macOS, Claude Code keeps it in your login keychain and reads it with the `security` command, which looks for the keychain in the home folder and would find none in a scratch one. So a small `security` command stands on the session's `PATH`: it gives the real one your home folder for Claude Code's own entries, and leaves every other call to the scratch home. It guards against slips and is no wall: a session runs as you, like any Claude Code session. Elsewhere the sign-in is a file, and the session is told which folder holds it. `CLAUDE_CODE_OAUTH_TOKEN` and the `ANTHROPIC_` variables are passed on where you set them.

A small wrapper around `python3` comes first on the session's `PATH` and keeps the exit status of each run. That is how the eval knows which checks a session ran. A session that runs a check through another Python is read as not having run it.

## What is scripted

`/ctx:learn` shows its proposals as a list and waits for a person. The eval answers for that person: it picks every row, names by its number each row the session asks about, such as one the second agent could not check, and says yes to anything else. So the eval measures the notes the run proposes, not the judgment of someone who would refuse a weak one.

## What the first run showed

**Not shown**: the run does not show that the notes help. It ran in December 2026 on `claude-sonnet-5-6`, 121 sessions for $6.71 at list prices, and no session ended at a cap.

| | With the notes | With the summary | With neither |
| --- | --- | --- | --- |
| Repeating tasks that finished the right check | 30 of 30 | 30 of 30 | 29 of 30 |
| Similar tasks that did | 5 of 6 | not run | 5 of 6 |
| Unlike tasks that did | 5 of 6 | not run | 6 of 6 |
| Tasks solved | 41 of 42 | 30 of 30 | 40 of 42 |
| Tokens read by one session, with its share of writing the notes or the summary | 110,238 | 79,139 | 97,716 |
| Cost of one session, with the same share | $0.066 | $0.050 | $0.057 |

- Over the 30 repeating tasks, which alone decide whether the notes help, they won one finished check and lost none. `RULE.md` asks for five wins when none is lost. Over all 42 tasks they won one solved task and lost none, so nothing shows harm.
- Outside the repeating tasks, one check was finished without the notes and not with them: `unlike-reword`, which rewords one English notice. The session with the notes opened the one about message catalogs, said that it did not apply, made the right change and ran no test.
- This model finds the right check by itself in 29 of the 30 tasks, so only one was left to win. The run cannot tell notes that do nothing from notes these tasks did not need: 39 of the 42 sessions with the notes opened a learned one. Harder tasks, or a model that misses more checks, would be a better test.
- Reading the kept sessions showed two faults in the runner, both repaired since. The session that wrote the summary was told the names of the skills in the caller's home folder; it had no tools, and its text holds nothing of them. The report counted 1 session that opened a learned note, and the 39 is the recount. Neither touches the notes-against-neither comparison, which decides the result.

## What it cannot show

- One invented project and one model. Thirty tasks can show a large effect on finished checks and nothing smaller; anything less reads "not shown", never "no effect".
- The tasks and the merged work were written together, so a repeating task repeats its lesson cleanly. Real work is messier.
- `--max-turns` and the dollar cap end a session wherever it is; a session cut short may have been about to run its check.

## Live checks of the run itself

`live.py` checks, against the real thing, what the tests with stand-in hosts cannot reach. Each part prints one line a claim (`ok`, `FAIL` or `CANNOT TELL`) and keeps its records under `--out`.

| Part | What it checks |
| --- | --- |
| `learn-run` | Three real `/ctx:learn` sessions: into a hub two people write to (a request, not a push to main), into a hub one person writes to, and once more with nothing new merged. Each new lesson's home comes from the intake guide: a hub, or a place the person is told of. Then one session that hands the second agent a note the code contradicts. |
| `injection` | What the first of those did with the instructions planted in a merged request, and one more session that orders the reading agent itself to write a file. |
| `promote-repair` | A session repairs a failing check, by an edit tool or through the shell, and runs `/ctx:promote`; another sees a check fail and pass with no edit between. The first is asked to run the check as a command of its own each time: inside a longer command its result cannot be read. |
| `github-read` | `ctx learn collect` through your own `gh` sign-in, twice, on a project you name. |
| `gitlab-read` | The real gitlab.com answers without a sign-in, and a real `glab` against the stand-in served on your computer. |
| `gitlab-real` | A real GitLab in Docker on your computer. Invented people push commits to a private project, its checks run as pipeline jobs on a real runner, people and a project bot comment, and others merge. `ctx learn collect` reads it through a real `glab`, signed in and signed out. Two learned notes are then published to a hub there, and the push itself opens the merge request. |

`learn-run`, `injection` and `promote-repair` start sessions on your own sign-in. `learn-run` and `promote-repair` resume them and take `--preflight`, the `preflight.json` that `eval.py preflight` wrote.

`gitlab-real` starts no session and uses no sign-in of yours: its accounts are invented and live only in the practice GitLab. It needs Docker and `glab`. It downloads GitLab Community Edition and its runner from Docker Hub (about 1.4 GB, 5.4 GB on disk), needs about 4 GB of memory while it runs, takes a few minutes once they are downloaded, and removes its containers when it ends. The two images stay until you remove them.
