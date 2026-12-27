# Changelog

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
