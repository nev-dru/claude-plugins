# Changelog

## 0.12.0

The unattended session-close review is removed. `/ctx:promote` always runs with you in the session.

- **If your `~/.config/ctx/config.json` has `"auto_promote": true`, the review that ran when a session closed no longer runs.** Nothing warns you: the setting is ignored, and so is `review_model`. Run `/ctx:promote` in the session instead. You can delete both keys.
- `ctx config auto-promote` and `ctx config review-model` are gone. `ctx config` prints the usage and exits 2.
- `ctx-promote publish` takes `main` only. The draft pull request mode (`publish … pr …`) is gone.
- The variables `CTX_REVIEW`, `CTX_VISIBILITY` and `CTX_NO_PERSONAL` do nothing. No setting hides private hubs from a run.
- A `plan.json` row carries `picked` and `widen_ok` in place of `confirmed`. A pick takes a row into a hub that confirms every change. Only a yes to that row moves a private note's text into a team hub. A selection or `all` no longer passes for that yes.
