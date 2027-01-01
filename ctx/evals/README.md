# ctx evals

- `smoke` checks that a session starts with the plugin loaded.
- `anchor-1` to `anchor-5` each ask one question about a repository and grade the answer. The repository is [`rumbaw/`](rumbaw), an invented Python project that `scaffold.sh` copies into each run's empty workspace.

Keep `CLAUDE.md`, `AGENTS.md` and `docs/ctx/INDEX.md` out of `rumbaw/`: they would hand Claude answers it should find in the files.

Run the anchor cases from the repository root:

```
claude plugin eval ctx --case 'anchor-*' --scaffold --allow-tools Write Edit --no-publish
```

Each run is a real Claude Code session on your own sign-in: three per case with the plugin and three without it. For a cheaper check, add `--runs 1 --ablation none`.

`ctx/tests/test_evals.sh` starts no session. It checks that `rumbaw/` still holds the answers the graders expect, so run it after changing either.

## The learning eval

[`learn/`](learn) asks whether the notes `/ctx:learn` proposes help the next session finish the right check. It has its own runner, since it compares three hubs over 42 tasks and decides by a rule written before the first run: see [`learn/README.md`](learn/README.md). `claude plugin eval` does not run it.

`ctx/tests/test_learn_eval.sh` starts no session. It checks the eval's tasks, readings and rule, and the practice hub its sessions read.
