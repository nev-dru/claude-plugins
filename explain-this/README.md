# explain-this

A Claude Code plugin that explains a code change. It draws a map of the change in your browser, and turns any part of it into a short lesson with questions.

The map is for changes too large to review line by line. It sorts the changed files into areas and shows, for each one, what it does, why, what it reaches outside itself and where to edit it by hand. Every sentence links to the line it rests on.

## Install

```
/plugin marketplace add nev-dru/claude-plugins
/plugin install explain-this@nev-dru
```

You need macOS or Linux, git and a recent Claude Code that is signed in. Nothing else has to be installed.

The first run downloads what it needs, about 70 MB, which takes a minute or two: Python 3.12, four Python libraries with what they need, and the grammars for 14 languages. On disk that is about 200 MB. An update of the plugin installs the libraries again.

- It uses the [uv](https://docs.astral.sh/uv/) on your `PATH`. Without one it downloads uv itself and checks it against the checksum in `bin/uv.pin`.
- On Linux it needs glibc 2.34 or later (Ubuntu 22.04, Debian 12).
- Later runs download nothing.

## Use it

In any repository:

```
/explain-this                  uncommitted changes, or the last commit when there are none
/explain-this main..HEAD       a range
```

Claude shows what the map would cover, the number of model calls and the highest cost, and asks. On your yes it draws the map and opens it in your browser, where it is served until the session ends. Claude Code may also ask its own permission question about the command that draws the map, since that is the one that spends.

- **Why the change was made.** When the same session wrote the code, Claude passes on the reasons given in the conversation. The map shows them as the session's own words, not checked against the code.
- **Questions.** Ask about the change in the same chat. Claude answers from the code the map cites, with file and line.
- **Lessons.** A button on each area makes a lesson about it.
- **Comments.** With [Plannotator](https://plannotator.ai) installed, line comments you send from it come back to the session.

## What it costs and what it sends

Each model call runs your own Claude Code once (`claude -p`), so it uses the account and the provider you are signed in to, Amazon Bedrock included. On a subscription the calls count towards your plan, and the dollar figures are only what they would cost at list prices.

- Nothing is asked before you see the price and say yes.
- A run stops before its next call once it has spent `max_cost_usd`, $3 by default. Calls already being made can end a little above that.
- The price names the most calls there can be when every answer passes its checks, then how many more when some fail. A run never makes more than the two together. It also stops before its next call once it has spent the highest cost shown. Trying again goes on from there, at a price of its own.
- Every answer is cached. Running the same command again after a stop asks only for what is missing.
- The calls carry the changed code and what it refers to. Files that look like secrets (`.env`, keys, credentials) are never read. Lock files and test data are named and not sent.
- Your hooks, plugins, MCP servers and `CLAUDE.md` files take no part in these calls, and neither does an [advisor model](https://code.claude.com/docs/en/advisor) you have set.

Everything it makes lives in `~/.local/share/explain-this/` (or `EXPLAIN_THIS_HOME`), never in your repository. The pages load nothing from the network, and the server listens on 127.0.0.1 only.

To remove it: `/plugin uninstall explain-this@nev-dru`, then delete that folder. With a uv of your own, `uv cache prune` clears what it kept.

## The map

Every changed file is in exactly one area, or in the list of files not read (secret-like, binary or too large). The most important area comes first. Each one shows:

- **What it does**, in sentences that each link to the line they rest on.
- **Why**, with the words it rests on and where they are: a commit message, a code comment, a plan or other document in the repository, or what the session that wrote the change said. With none of those it is marked a guess.
- **Blast radius**: who uses what the area edits, changed signatures, removed names still in use and changed code no test reaches.
- **After merging**: what will act differently, with the settings, environment variables, dependencies, commands and migrations the area changes.
- **To edit by hand**: the places to start, as file and line, and the tests to run afterwards.

Every file and line opens in your editor: VS Code, unless `config.toml` says otherwise. Lines are those of the change's last commit, so in a file edited since, a link may land a few lines off.

Counts, files, lines, the blast radius and the tests to run are worked out in code. The model names the areas and writes the sentences, and each sentence must quote the text it rests on, found once, word for word. A sentence whose quote fails is asked for once more, then dropped. A reason whose quote fails is shown as a guess.

One call sorts the files. It sees their names, their sizes and the names of the changed definitions. Then one call writes each area, at most 12.

## Lessons

An area's lesson teaches only that area's changed code: the big picture, 3 or 6 steps, and questions. Its button asks what the lesson is for, how well you know the code and its length, then shows its own price. Each lesson has a cost limit of its own.

- A step's sentences are checked against the code they cite, then by a reviewer pass. A step the reviewer rejects is rewritten once before anything is dropped.
- A question whose answer a program can check is checked: see "Checks" below.
- Dotted words open a definition, and `g` shows the whole glossary. Keys: ← → move, `t` transcript.
- An area's lesson may use an idea taught in an earlier lesson on the same map. It then names that lesson.
- A lesson belongs to the changed code it was made from. When that code changes, draw the map again.
- The map marks each area that has a lesson, and each lesson you have reached the end of.

"Stop the lesson" on its area, or Ctrl+C on the server, stops it before its next model call.

### Checks

An answer the model says a program can confirm comes with a small check, which the model writes. It runs in a throwaway copy of your repository, with a minimal environment that holds no credentials. It must pass with the right answer and fail with a wrong one.

The check has no network and can write only to its own folder and cache. That sandbox is macOS's own, so **on Linux no check runs**, and the answer rests on the code it cites alone. Python and Go checks run out of the box, and other languages need a line in `config.toml`.

## Settings

Copy [`config.example.toml`](./config.example.toml) to `~/.local/share/explain-this/config.toml`. It holds the cost limit, the size of model for each stage, the number of calls at once, the most areas on a map and the editor link.

| Size | Model |
|---|---|
| `small` | Claude Haiku |
| `medium` (default) | Claude Sonnet |
| `large` | Claude Opus |

| Variable | What it names |
|---|---|
| `EXPLAIN_THIS_HOME` | the folder for maps, lessons, settings and the cache |
| `EXPLAIN_THIS_CLAUDE` | the `claude` program to run, when it is not the one on your `PATH` |
| `EXPLAIN_THIS_UV_BASE` | another host to download uv from: `<base>/<version>/<build>.tar.gz` |

## Without the chat

`bin/explain-this` in the plugin's folder is an ordinary command.

```
explain-this map [A..B]                 draw the change map
explain-this run [A..B]                 the map, then a lesson on the whole change
explain-this run --area a2 [A..B]       a lesson on one area of a map already drawn
explain-this serve --open               serve the maps and lessons, and make lessons from the page
explain-this comments                   wait for comments sent from Plannotator and print them
explain-this blast [A..B] [--json]      what the change reaches outside itself, with no model call
explain-this import feedback.json       record answers given in a lesson opened from disk
```

`map` and `run` take `--price` to print the price and stop, `--yes` to skip the question and `--fresh` to ignore the cache. `explain-this COMMAND --help` lists the rest.

`blast` prints each list in two parts. **Certain** means the using file's own imports or scope say which definition a name is. **Possible** means only the name matches. It ends with what it cannot see in this change, such as names looked up while the program runs, and other repositories.

A repository has one index, which holds one change at a time, so commands that read a change take turns in it. One that has to wait says which command it is waiting for. A command left at its question ends after 10 minutes.

### Languages

| Languages | What is read |
|---|---|
| Python | definitions, imports, inheritance and every use of a name, from Python's own syntax tree |
| TypeScript, JavaScript, Go | definitions and uses, with imports followed inside the repository |
| Java, Rust, C, C++, C#, Ruby, PHP, Kotlin, Swift | definitions and uses, matched by name |
| Everything else | changed lines only |

## Develop

```
make build          uv sync, eslint, and the plugin's own first run
make lint test      needs uv and Node; tests of the pages need Google Chrome
make player-test    the pages' JavaScript
```

No test asks a model. The tests of the model calls run the real Claude Code against a stand-in for the API, and are skipped where `claude` is not installed. `make record` records one real run for the replay tests and spends about 35 model calls.

| Folder | What it holds |
|---|---|
| `explain_this/adapters/`, `store/`, `blast/` | reading a change into the index, and what it reaches |
| `explain_this/changemap/`, `prompts/map_*.md` | the map |
| `explain_this/pipeline/`, `verify/`, the other prompts | lessons and their checks |
| `explain_this/claude.py`, `engine.py`, `llm.py` | model calls, a run's cost limit, the cache |
| `player/` | the pages, with no dependencies |
| `skills/`, `bin/` | the command in Claude Code, and the launcher |

`tree-sitter` stays below 0.26, which corrupts memory on repositories of several languages (`tests/test_tags.py`).

After a change to the plugin, raise the version in `.claude-plugin/plugin.json`, `pyproject.toml` and `explain_this/__init__.py`: Claude Code updates an installed plugin only when its version changes.

## License

[MIT](./LICENSE)
