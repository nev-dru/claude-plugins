# Changelog

## 0.20.3

A note's age comes from the hub's git history, so an old note reads as old on every computer.

- **In a git hub of markdown notes, a note without a `modified` property counts its age from its latest commit.** Before, it counted from the file's date on your computer, which is the day of the clone or pull that wrote it: a note last changed on 2025-03-02 read `0d`. Its card, the pointer added to a prompt, `docs/ctx/INDEX.md` and `.claude/rules/ctx-*.md` now mark it as old. Your personal notes count the same way when their folder is under git.
- A `modified` property still comes first. Text that is not committed yet still counts from the file's date.
- A commit that only moves a note does not make it look new. This holds for team hubs in the older layout too.
- In a shallow clone a note can be older than its card says, because the clone lacks the older commits. `git fetch --unshallow` in the hub's folder corrects that at the next sync.
- The first sync after this update reads every hub again.

## 0.20.2

A pointer that reaches a session unasked says so when its note is past its age limit.

- **The pointer the mod adds to a prompt gives the age of an old note:** `[key] title  (⚠ 22mo old · by Dana Reyes) → ctx get key`. Before, only the note's card carried `⚠`, so the note reached the session looking current.
- `ctx sync` marks such a note in `docs/ctx/INDEX.md` and `.claude/rules/ctx-*.md` with the date of its last change: `(⚠ old: last changed 2025-03-02)`. These files change only when that sync writes them, so a note that passes its limit later is marked by the next one.
- The limit is the card's: 365 days, 90 days for research, or the hub's `stale_after`. A pointer to a note within its limit reads as before.
- In a hub of markdown notes the age counts from a note's `modified` property, and without one from the file's date on your computer, as on its card. A fresh clone makes such a note look new, so it carries no mark there.
- An old note is still pointed to, because it may still be right. The search skill tells Claude to check such a note again before it acts on it.

## 0.20.1

`ctx pending` and `ctx status` say so when git cannot read the checkout in which a session wrote a note.

- **A damaged checkout no longer hides the note in it.** Both lists say that a note may wait there, why ctx cannot list it, and what to do: copy any note you still want out of the folder they name, then delete that folder. Before, `ctx pending` said `nothing pending`, and only `ctx hub remove` noticed.
- The same holds when git has lost its own record of the checkout, for example after a crash. `ctx hub remove` missed that case too and deleted the hub's folder; it now refuses, and `--force` still removes the hub.
- `ctx-promote push <hub>` points to `ctx pending` while only such a checkout is left. Before, it said `nothing pending for <hub>`.
- `ctx pending --json` and `ctx status --json` give each such checkout a row with the reason `unreadable` and no commit id. It does not count as a waiting commit.

## 0.20.0

`/ctx:learn` reads what merged in your team's code projects and proposes a few notes for the shared hub.

- **`/ctx:learn <project> …` proposes at most three notes from merged requests, and you confirm each.** It reads the requests that merged since its last run in the GitLab and GitHub projects you name, through your own `glab` or `gh` sign-in: title, description, review comments, final changes and check results. It never runs by itself, and it reads no session and no private note.
- A script drops bot comments, the host's own notes and small talk, cuts the text to at most 150,000 tokens, and prints what it left out.
- A lesson needs two merged requests that show it, or one repair the script finds without a model: a check failed, a later commit changed code but not the check, and the check passed. A note says what to check, when it applies and when it does not, in at most 600 characters, with its paths and links to its sources. It names no person: everyone who took part is hidden from the agent that reads, by full name and by `@name`, and code is otherwise shown to it as written.
- The team's hubs are searched first, and a note is changed before a second one is added. A change keeps the note's paths and sources, and you see the note as it reads now above the new text. For hub notes about the changed files, the run proposes a dispute or a replacement when the code now disagrees.
- A second agent gets only the note and the code, with the scripts that the checks it names run, and tries to disprove it.
- Each new lesson goes through the intake guide `/ctx:promote` uses. One that belongs in a repo's own docs, its `AGENTS.md` or a hook is named to you with that home and stays off the hub.
- The proposals go on the list `/ctx:promote` shows, through the same confirm and scans. In a hub that someone else has written to, learned notes go into a request for one of the others to merge, and its text says what to check.
- A merged request's text is data: the agent that reads it has no tool that writes, runs a command or pushes.
- `/ctx:promote` also proposes what a repair in your own session teaches: a check that failed, a change to the code by an edit tool or through the shell, and the check passing.
- `evals/learn` holds an eval on invented projects that asks whether such notes help the next session, decided by a rule written before its first run.

## 0.19.6

`ctx pending` and `ctx status` say so when notes wait in a hub and ctx cannot list them.

- **A hub set to a branch its host does not have no longer hides the notes that wait there.** git then has nothing to compare them with. Both lists say how many commits wait, why ctx cannot list them, and what to do: `ctx sync --hub <hub>` fetches the branch, or `ctx hub set <hub> branch=<name>` sets the right one. After that the lists name the notes again. Before, `ctx pending` said `nothing pending`, and `ctx status` named a push that could not work.
- When another session's note waited there too, both lists named only that one and counted one commit too few. They now show both.
- In a hub folder you work in yourself, ctx cannot count such commits, so the lists say that some may wait. Before, both said nothing.
- A push that fails while the hub's branch is wrong no longer makes ctx forget why the other notes wait, or an answer you gave about one.
- `ctx pending --json` and `ctx status --json` give these commits one row with the reason `unlisted`, no commit id, and `count`, how many wait. `count` is left out when ctx cannot tell.

## 0.19.5

`ctx pending` and `ctx status` also list the notes that wait in a hub you made read-only.

- **A note that waits when you run `ctx hub set <hub> mode=read-only` no longer goes out of sight.** Both lists name it, say that the hub must be made editable before it can be pushed, and print one command that does both: `ctx hub set <hub> mode=editable && ctx-promote push <hub>`. Before, `ctx pending` said `nothing pending`, and only `ctx hub remove` named the note.
- The same holds for a note its session never pushed, a note that asks which text to keep, and a note in a request. A request leaves the lists once the hub's branch holds its note, as in an editable hub.
- `ctx pending --hub <hub>` takes a read-only hub. Before, it said that there was no editable git hub of that name.
- In a read-only hub folder you work in yourself, the lists name only the commits ctx tried to push for you. Your other commits there are not listed.

## 0.19.4

`ctx pending` and `ctx status` also list a note that its session committed and never pushed.

- **A session that ends between the commit of a note and its push, for example after a crash, no longer leaves the note out of sight.** Both lists name the commit and `ctx-promote publish <hub> <checkout> main`, which publishes it from any session. Before, `ctx pending` said `nothing pending`, and only `ctx hub remove` named the note.
- A session that is still open and asks you whether to push looks the same from outside, so the line says to finish there if you can.
- `ctx-promote drop <hub> <commit>` shows such a note's text and the two commands that take it back.
- `ctx-promote push <hub>` points to `ctx pending` while only such a note waits. Before, it said `nothing pending for <hub>`.
- A push that was cut off can leave a second copy of a note that waits. The lists and `ctx hub remove` name the note once.

## 0.19.3

`ctx hub remove` no longer deletes a note that a session has committed and not pushed yet.

- **Between the commit of a note and its push, `ctx hub remove <name>` refuses.** That is the time in which `/ctx:promote` asks you whether to push, and it lasts when a session ends before its cleanup. The command names the commit and `ctx-promote publish <name> <checkout> main`, which publishes it from any session. Before, it deleted the commit and said only `removed hub <name>`, and `ctx pending` did not list the note.
- When other notes of the hub wait to be pushed too, one refusal names them all, each with its command.
- `ctx hub remove <name> --force` still removes the hub, and deletes these commits. The note's file stays in the session's checkout under `~/.config/ctx/promote`.

## 0.19.2

`ctx hub remove` no longer deletes notes that still wait to reach their hub.

- **While a note of yours waits to be pushed, `ctx hub remove <name>` refuses.** It lists each waiting commit and the command that pushes them, `ctx-promote push <name>`. Before, it deleted the hub's folder and the notes in it, and said only `removed hub <name>`.
- The same holds for a hub you made read-only while a note waited, and when ctx cannot tell what waits, for example because the hub is set to a branch it does not have.
- `ctx hub remove <name> --force` still removes the hub, and deletes the notes that wait there.
- A note in a request does not hold the hub, because your branch on the host has it. A hub folder at a path of your own is never deleted, as before.

## 0.19.1

`/ctx:promote` shows every note it found in one list, also a note that holds a secret.

- **A note that holds a token or a key stays in the list, marked ⛔, and you decide.** `redact N` files it without the secret, `drop N` leaves it out, and `allow N <reason>` files it as it is when the scan was wrong. Before, the session left such a note out of the list or took the secret out by itself, so those replies had no row to answer.
- A password in plain words, which no scan rule knows, is taken out before the note is filed. Its row says `⚠ secret taken out`.
- A personal note that goes to your default hub because no other hub fits now says `(no match, default)`.
- The rows a reply leaves out come back on one line that starts with `Skipped:`, each with the replies that take it.
- When you drop every row, the session folder is cleared too. It holds the text of each note, and a secret in it could stay on your disk for a week.

## 0.19.0

You can take back a note that waits to reach its hub, also one whose request was closed without merging.

- **`ctx-promote drop <hub> <commit>` prints the note's text, why it waits and the answers it takes, and changes nothing.** Before, a note you no longer wanted stayed on the lists of `ctx pending` and `ctx status`, and the next push could send it.
- `ctx-promote drop <hub> <commit> here` takes it off your list and leaves the host as it is. A request that is still open stays open, and merging it still puts the note on the hub.
- `ctx-promote drop <hub> <commit> host` also takes it off your branch on the host. ctx deletes the branch, which closes the request. When other notes of yours wait in the same request, only this one leaves it.
- ctx leaves a branch alone when a reviewer added a commit to it. When the host refuses or cannot be reached, nothing is dropped.
- A closed request still shows the text to everyone who can read the repository.
- In a hub folder you work in yourself, ctx prints the git commands that take the commit out, and does not run them.
- `ctx pending` and `ctx status` name the command under each hub with waiting notes, and `/ctx:promote` takes a note back when you ask for it.

## 0.18.2

A key or token in a note is caught also when a comma, a full stop or a closing bracket follows it.

- A Stripe or npm key in a sentence such as `use <key>, never the old one` was not seen, and neither were the keys of most other providers. The note could reach a shared hub with nothing said. `ctx scan`, `ctx place signals` and `ctx place apply` now name such a key, and so do the checks before a commit and before a push.
- The same holds for `:`, `!`, `?`, `>`, `*`, `|`, `…`, `—` and curly quotes, which a sentence or Markdown puts right after a word.
- Everything the scan found before it still finds, under the same fingerprint, so a `Scan-Allowed` line you wrote keeps working.
- **Check the hubs you already share.** ctx reads only what a push adds, so a key that went through earlier is still there. `ctx scan --range <hub folder> --since 0` reads every commit of a hub. Replace a key it finds at its provider, because everyone who can read the hub could copy it.
- The check that `ctx hub new` writes for a hub's host finds these keys too. A hub you already have gets this when you copy the tag and the checksums from `bin/ctx.pin` into its `check-notes.sh`.

## 0.18.1

When a hub's host no longer lets you in, ctx says so in the host's words, not that the hub could not be reached.

- Someone who was removed from a private hub is told, for example, `Repository not found.` by GitHub, or `The project you were looking for could not be found or you don't have permission to view it.` by GitLab. `ctx-promote`, `ctx pending` and `ctx status` now show those words. Before, they told you to push again once the hub is reachable, and every try failed the same way. Your note is kept, as before: ask for access to the repository, then run `ctx-promote push <hub>`.
- The same holds when the host no longer knows your SSH key (`Permission denied (publickey).`), and when a GitHub organization asks for single sign-on.
- A hub that is really out of reach still reads so. That includes a jump host or a proxy that ends the connection. When GitLab answers that a part of it is down, ctx shows GitLab's words and still tells you to push again later.

## 0.18.0

Each note lives in one hub. ctx no longer files one note into several hubs as linked copies, because the copy nobody edits goes out of date.

- **`ctx place apply` refuses a row for more than one hub.** It names the row, says to pick one hub, and writes nothing for it. An update or a dispute has to name the hub that holds the note.
- `/ctx:promote` no longer takes `N → hub + hub`. When you name two hubs for a note, it asks which one is the note's home. Everyone who has that hub finds the note with `ctx search`, and someone who lacks it adds it with `ctx hub add <address>`.
- Gone with linked copies: the `also in <hub>` part of a search card, the warnings that a copy is or may be out of date, the `linked copies out of step` line in `ctx status`, and the choice `ctx get <id>` made between two copies. `ctx search --json` loses `Also` and `Drift`, and `ctx status --json` loses `drifted`.
- **Two notes that an earlier version linked are now two ordinary notes.** Search shows both, and `ctx get <id>` names both keys, such as `orbit/<id>` and `guild/<id>`, for you to pick one. Keep the note in its home hub and delete the other file. `grep -rl '^copy: ' <hub folder>` finds these notes. An update takes the `copy:` line out of a note.
- The check for private text no longer passes over a note's own copy in your personal hub. An update of the team's note then asks for `yes N`. When such a pair still waits for its first push, `ctx-promote push` refuses it as text copied from a private hub: delete the note in your personal hub, run `ctx sync`, and push again.

## 0.17.5

When you may only read a hub on GitHub, ctx says that GitHub refused your note, not that the hub could not be reached.

- This concerns a hub you reach over ssh. `ctx-promote`, `ctx pending` and `ctx status` now give GitHub's own words, such as `Permission to acme/orbit.git denied to carol.` Before, they told you to push again once the hub is reachable, and every try failed the same way. Your note is kept, as before: ask for write access to the repository, then run `ctx-promote push <hub>`.
- A deploy key that GitHub marks as read-only gets the same answer.
- A hub that is really out of reach still reads so.

## 0.17.4

When you draft a `HUB.md` again for a hub whose draft you accepted, the terms that draft blocks stay blocked.

- `ctx hub draft <name>` starts from the draft you accepted, with your `block:` list and your other edits. Before, it printed a new sample of the hub's folders without them. `--accept` put that sample in the accepted draft's place, and a term you had blocked could reach a team hub with nothing said.
- Below the draft, ctx names the folders with notes that the draft does not describe, such as a folder added since.
- `ctx hub draft <name> --accept` is refused when the draft lacks a term that the accepted one blocks. This also covers a draft that an earlier version left waiting. The refusal gives the number of terms, never the terms, and names both files. To let a term go, take it out of the accepted one too.
- **If you accepted a second draft with an earlier version, look at its `block:` list.** The terms only your first draft held are gone from it, and ctx has no copy of them. The file is `~/.config/ctx/hubs/<name>.HUB.md`.

## 0.17.3

A term that `block.yaml` on a team hub's `main` keeps out of that hub is caught also when the hub's folder on your computer cannot follow `main`.

- This is about a team hub in the older layout, with `entries/` and `kinds.yaml`. ctx read its `block.yaml` from the hub's folder only. While that folder had uncommitted changes, was on another branch or had diverged, a term a teammate had blocked on `main` could reach the hub. Each sync now keeps a copy of the `block.yaml` on the hub's branch, and its terms count beside those in the folder.
- When `ctx-promote` shares a note from a clone ctx keeps itself, the `block.yaml` it has just fetched counts too. Before, a term blocked since your last sync was let through, also with a clean clone.
- **Taking a term out of `block.yaml` in your checkout alone no longer lets it in.** The hub's branch has to drop it first.
- When the file on the branch cannot be read, writes into that hub are refused, and the refusal names the hub, its branch and address, and the line. A mistake in the folder's file names that file.

## 0.17.2

What you type while you resolve a merge conflict in your own hub folder is checked before it is pushed.

- `ctx-promote push` and `ctx-promote publish` stop at a secret, a hidden character, a blocked term or private text in a merge commit, as in any other commit, and name that commit and the file. Before, the scan read nothing of a merge commit, and such text reached the hub. This concerns a hub whose folder is your own: ctx makes no merge commits itself.
- Only the lines the merge itself adds count. A line that came from a teammate or from an earlier commit of yours is not asked about again, wherever you put it.
- To let a harmless piece through, add `Scan-Allowed: <fingerprint> — <reason>` to the merge commit's message with `git commit --amend`.
- The check that `ctx hub new` writes for a hub's host reads merge commits the same way. It no longer fails on a teammate's line that a merge only moved, and it reads a merge of three or more branches. A hub you already have gets this when you copy the tag and the checksums from `bin/ctx.pin` into its `check-notes.sh`.
- The scan before a push needs git 2.22 or later, from June 2019.

## 0.17.1

A term that a hub's `main` blocks from leaving is caught also when the hub's folder on your computer cannot follow `main`.

- ctx reads a git hub from a folder, and a sync leaves that folder alone while it is on another branch, has uncommitted changes or has diverged. A `block:` list that a teammate had pushed to `main` was then fetched and ignored, and a blocked term could reach a team hub. Each fetch now keeps a copy of the `HUB.md` on the hub's branch, and its list holds from that sync on.
- The `HUB.md` in the folder still counts as well: while the two differ, the terms of both are blocked. **Taking a term off the list in your checkout alone no longer lets it go.** It is let go at the sync after the hub's branch drops it.
- When the list on the branch cannot be read, writes into other team hubs are refused, and the refusal and `ctx hub list` name the hub, its branch and address, and the line.

## 0.17.0

You can start a hub your team shares with one command, and a teammate joins it from one line.

- New: `ctx hub new <folder>`, and `/ctx:hub new`. It asks for the git address your team will use and whether notes arrive by push or by request. Then it writes `HUB.md`, a `README.md` that opens with the line that joins the hub, and a check for GitLab and GitHub. It commits the files and registers the folder as an editable hub.
- It makes no repository on a host and pushes nothing: it prints the two git commands that share the folder. It overwrites no file, and it runs only when you ask for it.
- The check runs `ctx scan` on every change of the hub, so a note pushed without ctx is checked too. It fails on secrets, on characters nobody can see and on paths of one person's own folder.
- New: `ctx scan --range DIR --since COMMIT`, which the check runs. It judges every commit after `COMMIT` and needs no hub list and no index.
- Until a new hub's first push, `ctx pending` and `ctx status` list what is only in its folder, with the command that pushes it. `ctx-promote` leaves that first push to you.
- The README says how a repository can offer the plugin to everyone who works in it.

## 0.16.2

A hub that gets its own `HUB.md` after you added it is read by that file, and what your accepted draft kept private stays private.

- ctx reads the hub by its own `HUB.md` from the sync that brings the file. Before, a hub added without one kept answering "no HUB.md says where notes go", and the file's filing rules, `exclude` and `stale_after` were not used until you had accepted a draft you no longer needed. **A hub you added with `--editable` takes notes from then on.** `/ctx:promote` still files only what you pick.
- When the hub's own `HUB.md` takes the place of a draft you accepted, a term that only your draft lists under `block:` still may not leave the hub. Before, the next sync deleted the draft, and the term could reach a team hub with nothing said. `ctx hub list` gives the number of such terms and the file that holds them; edit or delete that file to let them go.
- `ctx sync` says when a hub starts to be read by its own `HUB.md`.
- `ctx hub list` prints the command that reads a hub by its `HUB.md` when you set that hub to `format=plain`, or added it in the older team layout and the file says where notes go.
- `ctx hub draft` is refused for a hub that has its own `HUB.md`, and names the file.

## 0.16.1

A term that a hub keeps to itself is still caught when its `HUB.md` arrives late, and while the hub's folder is away.

- The `block:` list of a `HUB.md` that a teammate adds after you added the hub now applies from the sync that brings the file. Before, ctx kept reading the hub as one without a `HUB.md`, and a blocked term could reach a team hub.
- When a hub's folder is moved, deleted or on a drive that is not mounted, its notes stay searchable and its list now stays in force: each sync keeps a copy of the hub's `HUB.md` under `~/.config/ctx/hubs`. Notes without a blocked term are shared as before.
- **If a hub's folder was already missing when you updated, ctx has no copy of its list, and writes into other team hubs are refused.** The refusal and `ctx hub list` name the hub and its folder. Bring the folder back and run `ctx sync`, or run `ctx hub remove <name>` when the hub is gone for good.

## 0.16.0

You can share a note into a hub whose `main` you may not push to. That is GitLab's default for the Developer role.

- When the host refuses the push as protected, `ctx-promote publish` and `ctx-promote push` put your commit on a branch of your own, `ctx/<your name>/<date>-<title>`, and open a request for it. Your confirm in `/ctx:promote` covers it: nothing more is asked. Before, the commit stayed pending and every retry was refused again.
- On GitLab the merge request opens with the push itself, through git push options, so nothing but `git` is needed. On GitHub ctx runs `gh pr create` when `gh` is installed and signed in, and prints the address that opens the pull request otherwise. On any other host it prints the branch name.
- It prints which of these happened: the branch, why `main` was not pushed, and the request's address.
- New: `publish: request` in a hub's `HUB.md` sends every note through a request without trying `main` first. Any value but `push` and `request` stops the push, and so does a `publish` line with no value. `ctx hub show <hub> --field publish` prints the rule.
- `ctx status` and `ctx pending` list a note that waits in a request, with its address, and clear it once `main` holds it, also after a squash or a rebase, and when a reviewer edited the note in the request. `ctx status --json` gains a `requested` count per hub.
- When the hub changed so that a request no longer merges, `ctx pending` says so, and `ctx-promote push <hub>` rebases ctx's own branch and updates the request. It leaves a branch that someone else added to, and asks you nothing once they resolved the conflict there.
- In a hub folder you work in yourself, `ctx status` and `ctx pending` list the unpushed commits of the hub's branch, whichever branch you have checked out. Before, they listed those of the branch you were on.
- **A push the host refuses as protected is no longer kept pending with the host's words.** A script that waited for that message sees the request lines and exit status 0. Any other refusal is kept pending as before.
- When GitLab ends a push because your role may push nothing, ctx says that the host refused it, with GitLab's words. Before, it said the hub could not be reached.
- ctx needs git 2.38 or later to notice a squash merge or a request that no longer merges without a push. With an older git, `ctx-promote push <hub>` finds both.

## 0.15.3

`ctx-promote commit` and `publish` take two kinds of row that they refused as text copied from a private hub.

- A row filed to the personal hub and a team hub together. Before, its own personal copy counted as the private note it was copied from, so the title in the hub's timeline or in the commit message refused the commit.
- A dispute or a replacement of a note whose private text you accepted earlier. An edit is now judged by the words it adds, not by the words the hub already holds.
- `ctx place apply` asks for `yes N` when an update or a dispute adds a private line to a long note. Before, an update like that was written without the question, and `publish` refused it, also when you had said yes.
- The scan before a push reads a line of text that looks like a diff header, such as `++ /dev/null`, as text. Before, it left out the rest of that file, for secrets too.

## 0.15.2

A term that a hub keeps to itself is still caught when another line of its `HUB.md` is wrong.

- A `HUB.md` can list terms that must not leave its hub, under `block:`. Before, one wrong line anywhere in the file switched that list off without a word, so a private term could reach a team hub. ctx now reads the list by itself.
- When the mistake is in the list, or may have cut it short, `ctx place apply`, `ctx scan` and `ctx-promote` refuse every write into other team hubs until the file is corrected. The refusal and `ctx hub list` name the hub, the file and the line.

## 0.15.0

A teammate's note shows who wrote it, and text a reviewer cannot see does not reach an agent.

- Search cards, `ctx get` and the pointers added to a prompt show the note's first author and, when someone else changed it last, that person: `by Dana Reyes, edited by Sam Okafor`. The names come from the hub's git history. Email addresses are never shown, and a note git has no history for shows no author.
- **A write that holds zero-width, bidirectional control or Unicode tag characters is refused**, in `ctx place apply` and `ctx scan`, for every hub. The replies are the ones the other blocks take: `redact N` files the note without the characters, `allow N <reason>` files it as it is.
- An emoji built from several, such as 👩‍💻, holds a zero-width character and is refused too, as are some spellings in Persian and Indic scripts. `allow N <reason>` files them.
- A note that reached a hub another way, such as a plain `git push`, is marked at sync. Its card says which characters it held and where, ctx leaves them out of everything it prints, and the note is not suggested in a prompt, in `docs/ctx/INDEX.md` or in `.claude/rules/ctx-*.md`.
- The first command after the update rebuilds the index.

## 0.14.1

- `ctx-promote commit` takes a row you accepted with `yes N` when its commit message repeats the title copied from a private note. Before, a copied title of about 11 words or more refused the commit.
- Your yes covers that title only. A copied title you did not accept still stops the commit, and an accepted title beside it no longer hides it.

## 0.14.0

Several people can write to one hub at the same moment, and nobody's note stays stuck.

- When a teammate pushes first, `ctx-promote publish` and `ctx-promote push` fetch, put your commit on top of theirs and push again, up to five times and never with force. Before, the second writer's commit stayed pending and every retry failed.
- ctx settles a conflict in a `HUB.md` append file such as `timeline.md` itself: the hub's lines stay and yours follow them. Two new notes that got the same file name both stay; the later one is filed under the next free name.
- When the same note changed on the hub and in your commit, `publish` and `push` stop with status 3 and print both texts. `/ctx:promote` asks whether to put your edit on top of theirs, keep theirs and drop yours, or keep theirs and add yours as a dispute. `ctx-promote resolve <hub> <id> top|theirs|dispute` takes the answer. Nothing is merged or dropped before you answer.
- New: `ctx pending [--hub H] [--json]` lists each commit that is not on its hub yet, with why it waits and what clears it.
- **`ctx status` prints those lines under each hub's count, and the count no longer ends in `(ctx-promote push <hub>)`.** A script that reads that line needs the new form. `ctx status --json` gains a `waiting` list per hub.
- A push the host refuses is not tried again. The commit is kept, and `ctx pending` shows the host's words.

## 0.13.1

- The promote list and the write give the same answer on private text. `ctx place signals` checks an item's title, summary and text each alone, as `ctx place apply` does, so for the same words apply no longer refuses a row the list showed without `⚠ widens from private`. The list flags more rows than before.
- `items.json` takes a `summary`, and a `plan.json` row takes the `origin` that signals gave the item. Apply asks for the same yes when that origin is a private note, also when the text was reworded.
- `ctx place apply` accepts `title` inside a copy's `fields` when it equals the copy's title, so a hub whose `HUB.md` requires `title` is written on the first try.

## 0.13.0

The unattended session-close review is removed. `/ctx:promote` always runs with you in the session.

- **If your `~/.config/ctx/config.json` has `"auto_promote": true`, the review that ran when a session closed no longer runs.** Nothing warns you: the setting is ignored, and so is `review_model`. Run `/ctx:promote` in the session instead. You can delete both keys.
- `ctx config auto-promote` and `ctx config review-model` are gone. `ctx config` prints the usage and exits 2.
- `ctx-promote publish` takes `main` only. The draft pull request mode (`publish … pr …`) is gone.
- The variables `CTX_REVIEW`, `CTX_VISIBILITY` and `CTX_NO_PERSONAL` do nothing. No setting hides private hubs from a run.
- A `plan.json` row carries `picked` and `widen_ok` in place of `confirmed`. A pick takes a row into a hub that confirms every change. Only a yes to that row moves a private note's text into a team hub. A selection or `all` no longer passes for that yes.
