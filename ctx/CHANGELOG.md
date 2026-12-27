# Changelog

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
