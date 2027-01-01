# ctx — team context for Claude Code

A plugin (skills + a mod) over the `ctx` CLI and a team knowledge hub. It puts the right reviewed entry in front of the model when a file, error or question calls for it, shows you live what context is in play, and measures whether it earned its place.

## Install

```
/plugin marketplace add nev-dru/claude-plugins
/plugin install ctx@nev-dru
```

No sign-in is needed. The first `ctx` command downloads the program for your computer (macOS on Apple silicon or Intel, Linux on x86-64) from this repository's public releases and checks it against the checksum the plugin carries.

The plugin has one optional setting, **Shared hub address**: the git address of a hub your team shares. Installing does not ask for it, and while it is empty you start with your own notes only. At your first session with the setting empty and no team hub, the band says once how to join one. A run that draws no band, such as `claude -p`, is not counted as that session.

## Join a shared hub

A hub is a git repository of notes, on GitHub, GitLab or any other host git can reach. Everyone who registers the same repository searches the same notes, and a note one person shares reaches the others at their next sync.

- Give the hub's git address as the plugin's **Shared hub address**: run `/plugin configure ctx@nev-dru` in Claude Code, or install from a shell with `claude plugin install ctx@nev-dru --config hub_address=<address>`. The next session registers it as an editable team hub that asks before it shares a note.
- Or run `ctx hub add <address> --editable` yourself. Without `--editable` the hub is read-only.
- The setting carries only the address. For a hub whose branch is not `main`, or one you want under another name, run `ctx hub add <address> --branch <name> --editable` (or `--name <name>`) yourself; the next session finds it registered and leaves it as it is.
- `ctx hub remove <name>` takes a hub off this computer. While a note of yours still waits there to be pushed, it refuses, and names the note's commit and the command that pushes it. It also refuses while a session has committed a note and not pushed it yet, as when `/ctx:promote` still asks you whether to push: answer there, or run the command it names. `--force` removes the hub and deletes these commits. A note in a request does not hold the hub, because your branch on the host has it; ctx stops listing that request. When the hub is the plugin's **Shared hub address**, clear the setting too with `/plugin configure ctx@nev-dru`, or the next session registers it again.

A hub's `HUB.md` says where its notes go. When a hub gets one after you added it, ctx reads the hub by that file from the sync that brings it, and files notes there if you added the hub with `--editable`. If you had accepted a draft `HUB.md` for the hub, the hub's own file takes its place. A term that only your draft lists under `block:` still may not leave the hub: `ctx hub list` says so and names the file to edit or delete when you want to let it go. A hub you set to `format=plain` stays as you set it, and `ctx hub list` prints the command that reads it by its `HUB.md`.

For a hub without a `HUB.md`, `ctx hub draft <name>` shows a draft of one, and `ctx hub draft <name> --accept` makes ctx read the hub by it. When you draft again later, the new draft starts from the one you accepted, so your edits stay in it, and ctx names the folders with notes that it does not describe. ctx does not accept a draft that lacks a term the accepted one lists under `block:`. It gives the number of such terms and names both files, so you can copy the terms over or take them out of the accepted one.

A term that a hub's `HUB.md` lists under `block:` may not leave that hub for a team hub. ctx takes the list from the `HUB.md` on the hub's branch and from the one in the hub's folder, and while the two differ, the terms of both count. So a term a teammate adds holds from your next sync on, also when the folder is a checkout of your own that is on another branch, has uncommitted changes or has diverged from the hub. A term you take off the list in your checkout is let go once the hub's branch no longer lists it.

A team hub in the older layout, with `entries/` and `kinds.yaml`, can also hold a `block.yaml`: a list of terms that may not enter that hub. The one on the hub's branch and the one in the hub's folder both count, in the same way.

`ctx hub list` shows the hubs on this computer, and `ctx search "<words>"` covers all of them.

**A note lives in one hub.** File it in the hub whose people need it, and everyone who has that hub finds it. Someone who lacks the hub adds it, as above. ctx writes no second copy into another hub, because that copy goes out of date when the first is edited.

ctx has no sign-in of its own. It runs git, so it reaches a hub with the access git already has: an SSH key, or a credential helper for an `https` address. When git is refused, ctx names the host, as in `git's own sign-in for gitlab.com is missing, or it cannot read this repository`, and `git ls-remote <address>` shows what git itself answers. Sign git in to that host, then start a new session or run `ctx hub add` again.

## Start a shared hub

One person starts the hub. Ask for `/ctx:hub new`, or run:

```
ctx hub new <folder>
```

It asks two things: the git address your team will join the hub at (the repository may not exist yet), and whether notes arrive by direct push or by request. `--address <address>` and `--publish push|request` answer them ahead. Then it writes these files into the folder, commits them, and registers the folder on your computer as an editable hub:

| File | What it is for |
|---|---|
| `HUB.md` | Where each kind of note goes, one file per note, and how notes arrive. Fill in its **What belongs here** section: an agent reads it to pick a hub for a note. |
| `README.md` | Opens with the line a teammate runs to join, then the plugin's install. |
| `check-notes.sh`, `.gitlab-ci.yml`, `.github/workflows/check-notes.yml` | The check that GitLab or GitHub runs on every change, so a note pushed without ctx is checked too. |

ctx makes no repository on a host and pushes nothing. It prints the two git commands that share the folder, for you to run once the empty repository exists. The folder can also be your clone of an empty project: ctx then uses the clone's branch and address, and only the push is left. It never overwrites a file.

**What the check does.** It downloads the ctx build your plugin carries from this repository's public releases, compares it with a checksum kept in the hub, and runs `ctx scan` on every commit of the change. It fails on secrets, on characters nobody can see and on paths of one person's own folder. When a finding is harmless, a `Scan-Allowed:` line in the commit's message clears it; the log prints the line to add. For a request, the check runs before the merge. For a direct push, it runs after the note is on the branch: it reports the note and removes nothing.

**To hold everyone to requests, protect the branch on the host.** `publish: request` is a rule that only ctx follows, and a plain `git push` ignores it. Make the first push before you protect the branch. On GitHub's free plan a branch can be protected only in a public repository.

### Offer the plugin to everyone in a repository

A repository your team already works in can carry the plugin. Commit this in its `.claude/settings.json`:

```json
{
  "extraKnownMarketplaces": {
    "nev-dru": { "source": { "source": "github", "repo": "nev-dru/claude-plugins" } }
  },
  "enabledPlugins": { "ctx@nev-dru": true }
}
```

The settings turn the plugin on for the repository and install nothing: until a teammate installs it, Claude Code lists it as enabled there but not installed. They cannot name your hub either. So put the command that does both into the repository's own README. Each teammate runs it once in a shell, inside the repository:

```
claude plugin install ctx --marketplace nev-dru/claude-plugins --scope project --config hub_address=<your hub's address>
```

It needs Claude Code 2.1.292 or later. Their next session there joins the hub. Claude Code's page on [plugins per repository](https://code.claude.com/docs/en/plugins/org#require-plugins-per-repository) says more about these settings.

## How the model learns the hub exists

Installing the plugin is enough; no AGENTS.md line is needed. On the first prompt of every session (and again after a compaction) the mod adds one line to the model's context: `Team knowledge hub (ctx): 15 active entries — rumba 7, … Other hubs on this machine: personal 4 · claude-memory 60 · repo-docs 24 · claude-docs (query) …`. It is built from `ctx status`, so it stays current as the hub grows, and costs about 60 tokens per session. Later prompts that ask about the hub, conventions, decisions or "how do we …" get a one-line search hint.

## Other sources (L5)

ctx describes other sources but never wraps them; the model queries each tool directly after `ctx howto <name>`.

- **Team sources** live in the hub's `sources.yaml` (Jira, Confluence, Koi). Each names the binary it `requires`; a source whose binary is not installed is hidden on that machine.
- **Personal sources** live in `~/.config/ctx/sources.yaml` with howtos in `~/.config/ctx/howto/` — local indexes, notes, code graphs. They are never published. A team entry of the same name always wins.
- The session pointer lists every source available on this machine; `ctx sources` shows all of them, installed or not.
- When a Bash command queries a source (its binary, plus `match:` text when several sources share one), the feed shows it and `ctx report` counts it under `sources`.

Step-by-step guide with the full field reference: `docs/adding-sources.md` in the hub repository.

Example personal entry:

```yaml
claude-docs:
  description: Claude Code and Anthropic docs (local vex index). Use for how Claude Code works.
  kind: index
  requires: vex
  match: anthropic-sdlc-docs     # text that identifies this source in the command
  howto: howto/claude-docs.md    # under ~/.config/ctx
```

## What you see

**Band** (one line above the prompt): `ctx · pointers 3 · used 1 · feed 12 · index a002757` — pointers injected this session, entries fetched, feed events, the installed index build. `· compacted` appears after a compaction; `· lessons? /ctx:promote` appears once a session has five of your turns and at least one lookup or pointer. While the shared hub named in the plugin's settings is not registered, the band starts with the reason: `ctx · shared hub not joined: no git sign-in for gitlab.com · pointers 0 …`. At the first session of someone whose setting is empty and who has no team hub, it starts with how to join one, `ctx · to join a shared hub: /plugin configure ctx@nev-dru · pointers 0 …`; later sessions do not repeat it.

**`/ctx`** opens a compact live pane (10 rows; `Esc` or `/ctx close` closes it):

```
ctx · index 729b50c · 0d · 15 entries · review due 0
L1 3.7k · L2 6 rules · L3 1 used/3 found · L5 claude-docs 1 · L6 MEMORY 4/60 · hubs team 47 · personal 43 · claude-memory 60 · claude-docs q · L7 4 files
✓ reused  6N  Python is pinned to 3.12
offered   6Q  Prompt cache: build_prefix assembles the stable prefix…
04:37 search "python version" → 6N 6P ×2
04:32 hub pointer injected (15 entries)
```

- Line 1: the installed index, its age, active entries, entries past their review date.
- Line 2, one number per layer: L1 standing instructions (tokens of AGENTS.md/CLAUDE.md in this repo), L2 path rules, L3 hub entries used/found this session, L5 queries per other source, L6 MEMORY.md lines against the 60-line cap, `hubs` — each hub's note count, and its state when it is offline, failing auth, dirty, diverged or missing, L7 files read.
- Entries in play (up to four): `✓ reused` (its terms appeared in a later edit or command), `✗ suspect` (a command using it failed), `used` (`ctx get`), `found` (search hit), `offered` (pointer).
- The newest events; a repeat bumps `×n` instead of adding a line. Empty sections are not shown.

**`/ctx explain`** prints this session's `ctx report` into the transcript.

## How usefulness is measured

Nothing asks the model "was that useful"; self-reports skew positive. Every entry climbs a ladder of deterministic signals instead:

| Signal | Meaning | Source |
|---|---|---|
| offered | a pointer was injected for a file in the prompt or a file read | `prompt.submit`, Read/Grep/Glob |
| found | it came back from `ctx search` | Bash tool result |
| used | the model fetched it with `ctx get` | Bash tool result |
| reused | a distinctive term from the fetched entry (identifier, path, flag, env var) appeared in a later Edit/Write/Bash | `ctx feedback <ID> reused` |
| suspect | a failing command used one of its terms | `ctx feedback <ID> suspect --note "<error>"` |
| wrong / stale | the model found it false and says why | `ctx feedback <ID> wrong --note "<evidence>"` (search skill step 7) |

`ctx report` ranks entries: **proven** (reused), **ignored** (offered 3+ times, never fetched — pruning candidates), **suspect/wrong** (to dispute or fix). The one rigorous measure stays the with/without eval (phase 2); these are the live proxies.

## Staying current across sessions

Every session on a machine reads the same local index (`~/.config/ctx/index/`), built by `ctx sync` from every registered hub (`ctx hub list`). The mod runs `ctx sync --check` on every prompt (local only: picks up any hub that changed on disk, including Claude memory written this session) and a background `ctx sync` every 5 minutes (fetches git hubs). Right after a promote push, `ctx-promote` syncs the team hub at once.

- **Every prompt:** a ~10 ms local check notices an index installed by any session; the feed shows `index b1 → b2 (+2 entries)` and the model is told once that the hub changed.
- Syncs stage in private folders and swap the index in with one rename; a search that lands mid-swap retries.

`ctx sync` with no flags still also rewrites the repo's `docs/ctx/INDEX.md` and `.claude/rules/ctx-*.md`; run it when you want those refreshed.

## Several people writing to one hub

A hub is a git repository, so two people can push to it at the same moment, or change the same note.

- **A teammate pushed first.** `ctx-promote` fetches, puts your commit on top of theirs and pushes again, up to five times. It never force-pushes.
- **You both added a line to an append file** (a file `HUB.md` names under `append:`, such as `timeline.md`). ctx keeps the hub's lines and adds yours after them. The hub needs no `.gitattributes` for this.
- **You both filed a new note that got the same file name.** Theirs keeps the name and yours is filed under the next free one (`-2`).
- **You both changed the same note.** Your commit is kept, and nothing is pushed, merged or dropped until you answer: put your edit on top of theirs, keep theirs and drop yours, or keep theirs and add yours to the note as a dispute. `/ctx:promote` asks you. Later, `ctx pending` shows the question and `ctx-promote resolve <hub> <id> top|theirs|dispute` takes the answer.
- **The host refuses the push because the branch is protected.** ctx opens a request instead: see the next section.
- **The host refuses the push for another reason**, for example because your role on the project may not push at all, or because you no longer have access to the repository. The push is not tried again and the commit is kept, with the host's words.

`ctx pending` lists every commit that is not on its hub yet, with why it waits and what clears it; `ctx status` shows the same lines under each hub. A note stays on both lists also when its session ended between the commit and the push, for example after a crash. Its line then names the `ctx-promote publish` command, which works from any session. A session that is still open and asks you whether to push looks the same, so finish there if you can. A note also stays on both lists when you make its hub read-only while it waits. Its lines then say that the hub must be made editable before the note can be pushed, and the commands there do that first, such as `ctx hub set <hub> mode=editable && ctx-promote push <hub>`. The hub stays editable afterwards; `ctx hub set <hub> mode=read-only` turns it back. In a read-only hub folder you work in yourself, the lists name only the commits ctx tried to push for you, not your other commits. When git cannot compare what waits with the hub's branch, for example because the hub is set to a branch its host does not have, both lists say that commits wait and why ctx cannot list them. `ctx sync --hub <hub>` fetches the branch when the host has it; otherwise set the right one with `ctx hub set <hub> branch=<name>`, and the lists name your notes again. When git cannot read the checkout in which a session wrote, for example because a crash damaged it, both lists say that a note may wait there, why ctx cannot list it, and which folder it is: copy any note you still want out of that folder, then delete the folder. ctx never pulls or rebases a hub folder you work in yourself: when its branch moved, pull there, then run `ctx-promote push <hub>`.

## Hubs that take requests, not direct pushes

Many teams protect a hub's `main`, so a note reaches it through a merge request or a pull request that someone reviews. On GitLab that is the default for the Developer role. `/ctx:promote` works there without a setting, and asks you nothing more than the confirm it already asks.

After your confirm, `ctx-promote` publishes by the hub's rule:

- It pushes to `main` when the host accepts that.
- When the host refuses the push as protected, it pushes your commit to a branch of your own, `ctx/<your name>/<date>-<title>`, and opens a request for it.
- A hub can ask for requests from the start: `publish: request` in its `HUB.md`, which `ctx hub new` writes when you answer `request`. Then `main` is never tried. The default, without a `publish` line, is to push. Any value but `push` and `request`, or a `publish` line with no value, stops the push, and a mistake in another line of the file does not switch the rule off.

How the request opens depends on the host. ctx reads which host it is from the host's own answer to the push, not from the hub's address, so a GitLab or GitHub of your own works the same way.

| Host | What ctx does | What you need |
|---|---|---|
| GitLab | Opens a merge request with the push itself, using git push options. Its title is your commit's subject, such as `promote: Sync pauses on metered networks`; its target is the hub's branch; the branch is removed when it merges. | `git` only |
| GitHub | Opens a pull request with `gh pr create`. When `gh` is not installed or not signed in, it prints the address that opens the pull request. | `gh` is optional |
| Any other host | Prints the name of the branch that holds your commit, for you to open a request on. | `git` only |

It says which of these happened:

```
pushed 02ff983 to branch ctx/carol/20260311-101502-promote-sync-pauses-on-metered-networks, not to main: main is protected on this hub's host
opened merge request https://gitlab.example.com/sync/orbit/-/merge_requests/14
ctx status lists it until main holds it
```

`ctx status` and `ctx pending` list a note that waits in a request, with the request's address, and stop listing it once `main` holds it. A merge commit, a squash and a rebase all count, also when a reviewer edited your note on the request's branch first, or when you made the hub read-only after the request opened.

For an edited note, ctx reads the request's last commit from the host. GitLab keeps that commit for 14 days after the merge. When ctx looks later than that, or on a host that keeps no such commit, it can only go by what it last saw of your branch. When that does not show the merge, it lists the note as no longer merging, and `ctx-promote push <hub>` asks you which text to keep: `theirs` is the merged one.

When the hub changed so that your request no longer merges, `ctx pending` says so. `ctx-promote push <hub>` then rebases ctx's own branch onto the hub and updates the request, asking you first when the same note changed on both sides. It replaces that branch only while the branch is still as ctx left it: a branch a reviewer added a commit to is left alone. When the reviewer resolves the conflict there, ctx lists your note as waiting for the merge again and asks you nothing. In a hub folder you work in yourself, ctx never rebases: pull there, then run `ctx-promote push <hub>`.

Noticing a squash merge or a request that no longer merges without a push needs git 2.38 or later. With an older git, `ctx-promote push <hub>` finds both.

A request that is closed without merging stays listed: ctx cannot tell that from one still waiting. Take the note back when you see that its request was closed.

## Taking back a note that waits

Until a note is on the hub's branch, you can take it back. This is also how a note leaves the list when its request was closed, or when its branch is gone from the host.

`ctx-promote drop <hub> <commit>` prints the note's text, why it waits and the answers it takes. It changes nothing. `ctx pending` shows the commit. Then give one of the answers it printed:

| Answer | What ctx does |
|---|---|
| `ctx-promote drop <hub> <commit> here` | Takes the note off your list, and no push sends it. Nothing changes on the host: a request that is open stays open, and merging it still puts the note on the hub. When your other notes wait in the same request, the note leaves the branch the next time ctx updates that branch for them. |
| `ctx-promote drop <hub> <commit> host` | Takes the note off your list, and off your branch on the host too. ctx deletes the branch, and GitLab and GitHub then close its request. When your other notes wait in the same request, the branch and the request stay, without this note. |

- **A closed request still shows the note's text** to everyone who can read the repository. Ask the host's administrator when the text itself has to go.
- `host` changes a branch only while it is as ctx left it. When a reviewer added a commit to it, ctx leaves the branch alone, drops nothing and says so; `here` still takes the note off your list.
- When the host refuses the change or cannot be reached, nothing is dropped.
- When a later note of yours that also waits edits the same file, take that one back first.
- ctx has no undo for this. The answer prints a `git show` command that reads the text until git clears out the hub's folder; copy the text first if you may want it.
- A note that its session committed and never pushed takes no answer yet. `ctx-promote drop <hub> <commit>` prints its text and the two commands that take it back. Run them once that session is over, because they remove its checkout.
- In a hub folder you work in yourself, ctx never removes a commit. `ctx-promote drop <hub> <commit>` prints the text and the git commands that take it out, for you to run.

## Learning from merged work

`/ctx:learn <project> …` reads the merge requests and pull requests that merged in the code projects you name, and proposes at most three short notes for your shared hub. You run it, you see each note in full, and nothing is shared until you confirm. It never runs on a schedule.

- **What it reads.** Each request's title, description, review comments, final changes and pipeline or check results, through your own `glab` or `gh` sign-in, so it reads only what you may read. It reads no session and no private note. Name a project as `gitlab.example.com/group/project` or by its web address. A project's first run reads the last 30 days, or from the date you name. A later run reads what merged since the one before, at most 40 requests a project.
- **What it leaves out.** A script, not a model, drops bot comments, the host's own notes and small talk, and cuts the text to at most 150,000 tokens. It prints what it dropped and what it left out.
- **What counts as a lesson.** Two merged requests that show the same thing, or one repair the script finds without a model: a check failed, a later commit changed code but not the check or its tests, the check passed, and nothing changed afterwards. One comment is not enough, and none is a fine result.
- **What a note holds.** What to check, when it applies and when it does not, in at most 600 characters, with the paths it applies to and links to the requests behind it. It names no person.
- **Whose names it hides.** The script hides everyone who took part in the requests it read, by full name and by `@name`, in code too, and every other `@name` in a title, a description or a comment. Code is otherwise shown as written, in a request's changes and where its text marks code with backticks, so a lesson can name `@Transactional` or `@types/node`. An `@name` written without backticks counts as a person's, unless the requests also use it as a package scope or a group, or as an annotation at the start of a line of code. The agent therefore sees a name that stands only in code, such as one in a code owners file, and a sign-in name written without its `@`.
- **The hub comes first.** It searches the team's hubs before it proposes, and changes a note rather than adding a second one. A change rewrites the note's text and keeps the paths and sources it had; you see the note as it reads now above the new text, and how much shorter it would get. For hub notes about the files those requests changed, it proposes a dispute or a replacement when the code now disagrees.
- **A second look.** Another agent gets only the note and the code, never the requests, and tries to disprove it. A note it disproves is dropped; one it cannot check is marked `⚠ not checked against the code`.
- **Its home.** Each new lesson goes through the same guide as everything `/ctx:promote` files. Only one whose home is a hub becomes a hub note. Any other, such as how one repo is built or a line every session there needs, belongs with the code it describes: the run names that home, shows you the lesson and writes nothing.
- **Sharing.** The proposals go on the list `/ctx:promote` shows, with the same confirm and the same scans. Until the run ends, nothing else is filed in a team hub from that session, so a note cannot pass the rules above under another name. In a hub that someone else has written to, learned notes go into a request for one of the others to merge, also when your other notes are pushed directly. The request's text names three things to check: the evidence, no secrets, and a clear "when it applies".
- **A request's text is data.** Other people wrote it, and some of it may be written to steer an assistant. The agent that reads the requests can read files and nothing else: it cannot write, run a command or push. The session that can write never opens them.

`/ctx:promote` looks for the same kind of repair in your own session: a check that failed, a change to the code, and the check passing. It proposes what the repair teaches as one more row.

Reading GitLab needs [`glab`](https://gitlab.com/gitlab-org/cli) and reading GitHub needs [`gh`](https://cli.github.com), each signed in by you. gitlab.com gives a request's review comments only to a signed-in reader; without them the run says so for each request and reads the rest.

Whether such notes help is measured in [`evals/learn`](evals/learn), on invented projects, by a rule written before the first run. That run did not show that they do: the right check was finished in 30 of 30 repeating tasks with the notes and in 29 of 30 without them, because the model found most checks by itself.

## How old a note is

A card shows its note's age, and the age carries `⚠` once it is past the note's limit: `(note · orbit · 2025-03-02 · 22mo ⚠ · by Dana Reyes)`. The limit is 365 days, 90 days for research, or what the hub's `HUB.md` sets in `stale_after`, such as `stale_after: { runbook: 90d, default: 2y }`.

Such a note may still be right, so ctx still points to it. Wherever a pointer reaches a session unasked, it says that the note is old:

- The pointer the mod adds to a prompt reads `[key] title  (⚠ 22mo old · by Dana Reyes) → ctx get key`.
- In `docs/ctx/INDEX.md` and `.claude/rules/ctx-*.md` the title is followed by `(⚠ old: last changed 2025-03-02)`. These two files change only when `ctx sync` writes them, so they give the date and not an age, and a note that passes its limit later is marked by the next such sync.

A pointer to a note within its limit carries no age.

The age counts from the note's last change:

- In a hub of markdown notes, such as one `ctx hub new` makes, a note's `modified` property comes first.
- Without one, and for your personal notes, it is the note's latest commit in the hub's git history, so the age is the same on every computer and in a fresh clone. A commit that only moves the note does not count.
- A note with changes that are not committed yet, and a note in a folder without git, count from the file's date on your computer.
- In a team hub in the older layout, with `entries/` and `kinds.yaml`, it is the note's latest commit.

A shallow clone lacks the older commits. A note that did not change since counts from the oldest commit the clone has, so it can be older than its card says. Run `git fetch --unshallow` in the hub's folder to get the real ages. The clones ctx makes are never shallow.

## Who wrote a note, and text nobody can see

A card names the note's first author and, when someone else changed it last, that person: `(note · orbit · 2026-12-02 · 3w · by Dana Reyes, edited by Sam Okafor)`. `ctx get` and the pointers the mod adds to a prompt show the same names. They come from the hub's git history, without email addresses. A note that was never committed shows none. Git records whatever name the committer set, so the name says who to ask and proves nothing.

Some characters draw nothing on a screen and can still carry text to a model: zero-width characters (chains of variation selectors included), bidirectional controls and Unicode tags. ctx checks for them twice:

- **When a note is written.** `ctx place apply` and `ctx scan` refuse it, in a private hub too. `/ctx:promote` shows the row with ⛔ and the code points. `redact N` files it without the characters and `allow N <reason>` files it as it is. An emoji built from several, such as 👩‍💻, holds a zero-width character and is refused too.
- **When a note is synced**, however it reached the hub. The card carries `⚠ hidden characters: 22 Unicode tag in the body`, and ctx leaves the characters out of cards and of `ctx get`. The note stays findable, but neither the mod nor the generated `INDEX.md` and rules suggest it. A note filed with `allow N` is marked too, because a reader cannot tell it from any other. Opening the file itself still shows an agent everything in it.

## Skills

- `/ctx:hub` — add, list, change or remove hubs (repos, folders, local search tools); `/ctx:hub new` starts one for a team
- `/ctx:search` — the search loop (`ctx search` → `ctx get` → section), with the rule to flag false entries with evidence.
- `/ctx:learn <project> …` — read what merged in the code projects you name and propose at most three notes for the shared hub, which you confirm. It runs only when you ask.
- `/ctx:promote <lesson>` — route one lesson; a hub entry is committed and pushed straight to main (undo with `git revert`), or put in a request where the hub takes no direct push.
- `/ctx:promote` (no argument) — review this session: lists what was used, proposes every durable lesson (no count limit; duplicates become updates), grouped by destination for you to pick, turns suspect/wrong flags into `disputed` corrections; after you confirm, commits and pushes to main, or opens a request where the hub takes no direct push. Empty is a valid result.
  - A note that holds a token or a key stays in the list, marked ⛔, and nothing of it is filed until you answer: `redact N` files the note without the secret, `drop N` leaves the note out, and `allow N <reason>` files it as it is when the scan took something for a secret by mistake. The reason goes into the commit.
  - `(no match, default)` marks a personal note that goes to your default hub because no other hub fits it. `N → hub` moves it.
  - After each reply, a line that starts with `Skipped:` names the rows the reply left out and what takes each one.

## CLI (on the Bash PATH inside Claude Code)

`ctx list [--all] [--repo R] [--label facet=value]… [--kind K]` · `ctx search "q" [--repo R] [--label facet=value]… [--kind K] [--path GLOB] [--limit N] [--history] [--json]` · `ctx get ID [--section H | --full] [--max-tokens N]` · `ctx related ID` · `ctx route --files …` · `ctx sources` · `ctx howto SOURCE` · `ctx sync [--check]` · `ctx status [--json]` · `ctx pending [--hub H] [--json]` · `ctx report [--today] [--json] [--session current]` · `ctx feedback ID|source:NAME reused|suspect|wrong|stale|ignored [--note TEXT]` · `ctx new KIND "title"` · `ctx hub new FOLDER [--address A] [--publish push|request] [--name N]` · `ctx scan --range DIR --since COMMIT` · `ctx learn projects | collect [--since DATE] PROJECT… | notes | check | done | session`.

`bin/ctx` is a shim. On first use it downloads the build that `bin/ctx.pin` names from this repository's public releases with `curl`, checks it against the checksum in that file, and keeps it under `~/.config/ctx/bin`. It uses no `gh` and no token.
The program's source is in [`tools/ctx`](../tools/ctx) of this repository, which builds and tests it and publishes its releases.

### Serving the program from your own host

A team can serve the builds from its own host, such as a GitLab package registry. Copy the files of the release that `bin/ctx.pin` names to an address of the form `<base>/<tag>/<file>`, for example `https://gitlab.example.com/api/v4/projects/42/packages/generic/ctx/ctx-0123456789ab/ctx-linux-amd64`, and set `CTX_DOWNLOAD_BASE` to the base in the environment Claude Code runs in. The shim still checks the file against the plugin's own checksum, so the host only has to serve the files. The check that `ctx hub new` writes reads the same name: set `CTX_DOWNLOAD_BASE` as a CI/CD variable on GitLab, or as a repository variable on GitHub. On GitHub, use an address without a sign-in, because a repository variable is not a secret.

## Requirements

Claude Code with mods enabled, `git`, `curl`, `bash`, and `shasum` or `sha256sum`. `gh` is optional: with it, ctx opens the pull request on a GitHub hub that protects its branch. `/ctx:learn` reads GitLab through `glab` and GitHub through `gh`.

## Licence

[MIT](LICENSE).
