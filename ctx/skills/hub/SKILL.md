---
name: hub
description: Start, register, inspect or change context hubs — start a new hub a team shares; add a git repo, a folder (an Obsidian vault, a project context repo) or a local search tool as a hub that ctx search covers; list hubs; make one editable or read-only; stop or start confirmations; remove one. Use when the user says "start a shared hub", "make a hub for my team", "add this repo/folder as a hub", "register a hub", "what hubs do I have", "make <hub> editable", "stop asking me before writing to <hub>" or "remove <hub>".
allowed-tools: Bash(ctx hub *) Bash(ctx search *) Bash(ctx sync *) Bash(ctx-promote *) Read
---
1. `ctx hub list` first, so you know which names are taken and what exists.
2. A git repo or a folder:
   - If the user has not said, ask one question: read-only or editable? (Read-only is the default.)
   - `ctx hub add <git-url-or-path> [--name <short-name>] [--editable]`. The name defaults to the repo or folder name; a git hub is cloned under ~/.config/ctx/hubs unless `--path <dir>` puts it somewhere the user will open it (an Obsidian vault).
   - If the output shows a drafted HUB.md (the hub had none), show it and ask whether it matches how the hub is organised. On yes: `ctx hub draft <name> --accept`. On corrections, edit the draft file the command printed, then accept.
   - `ctx hub draft <name>` later starts from the draft the user accepted and names the folders with notes it does not describe: ask whether to add them under `notes:`. When `--accept` is refused because the accepted draft blocks terms this one does not, tell the user the number and the file. Copy the terms over unless they want to let them go; take a term out of the accepted draft only when they ask.
   - To put an accepted draft into the hub itself (so teammates get it): `ctx-promote start <name>`, `ctx hub draft <name> --commit <checkout>`, then `ctx-promote commit <name> <checkout> "hub: add HUB.md"` and `ctx-promote publish <name> <checkout> main`.
   - When the hub gets its own HUB.md later, `ctx sync` reads the hub by it, and `ctx hub draft <name>` is refused: there is nothing to accept. If `ctx hub list` says that terms `still may not leave hub <name>`, the user's accepted draft blocks terms the hub's HUB.md does not list. Tell the user, and edit or delete the file it names only when they ask.
   - Team hubs default to `confirm: before-sharing` (save and commit without asking, one question before pushing). Suggest `--confirm every-change` only when the user wants to pick each row.
   - Finish with `ctx search --hub <name> "<a word from the hub>"` to show it works.
3. A new hub for a team (`/ctx:hub new`), only when the user asks for one. Never suggest it.
   - Ask in one question for what they have not said: the folder; the git address the team will use (the repository may not exist yet); whether notes arrive by push or by request (a review first); and what belongs in the hub.
   - `ctx hub new <folder> --address <git-address> --publish push|request [--name <short-name>]`. It writes HUB.md, README.md and the check GitLab and GitHub run, commits them and registers the folder. It overwrites nothing: when it refuses, tell the user why and let them choose.
   - Put the user's own words under "What belongs here" in `<folder>/HUB.md`, and one line about the hub after `description:`. Show both, then `git -C <folder> commit -m "hub: say what belongs here" HUB.md`.
   - Give the user the git commands and the join line exactly as printed. Making the repository and the first push are theirs: do neither unless they ask you to.
4. A local search tool (a database with a CLI that prints JSON): run the user's sample query once to see its JSON fields, then `ctx hub add --name <name> --query '<command with {q}>' --get '<command with {id}>' --map id=<field>,title=<field>,summary=<field>,path=<field>`. `{q}` and `{id}` must be whole arguments.
5. Changing a hub: `ctx hub set <name> key=value …` — mode (read-only|editable), visibility (private|team), confirm (never|before-sharing|every-change), vectors (true|false), exclude (comma-separated globs), branch, timeout.
6. Removing: `ctx hub remove <name>`. If it refuses because of unpushed or uncommitted work, tell the user what is at stake; pass `--force` only when they say so. When it names commits the hub does not have, those are notes of the user's that still wait to be pushed, and `--force` deletes them: ask whether to push them first, and on yes run the command it printed. A hub at the user's own path is never deleted, only unregistered. When the hub is the plugin's Shared hub address, the next session registers it again unless the user clears the setting too with `/plugin configure ctx@nev-dru`.
7. Where personal items with no matching hub go: `ctx hub default <name|none>` (default: personal).
Never edit ~/.config/ctx/hubs.yaml by hand; the commands validate it.
