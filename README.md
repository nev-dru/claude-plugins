# nev-dru's Claude Code plugins

Personal plugin marketplace for [Claude Code](https://claude.com/claude-code).

## Install

```
/plugin marketplace add nev-dru/claude-plugins
```

## Plugins

| Plugin | Repo | Description |
|---|---|---|
| `agents-md` | [nev-dru/agents-md-plugin](https://github.com/nev-dru/agents-md-plugin) | Generate, audit, and maintain evidence-based AGENTS.md context files. |
| `pseudoplan` | [`pseudoplan/`](./pseudoplan) (in this repo) | Plan code changes as reviewable pseudocode, approved in the browser before any code is written; also reviews existing diffs. |
| `ctx` | [`ctx/`](./ctx) (in this repo) | Shared context for a team: search notes kept in git repositories on GitHub, GitLab or any git host, share lessons to them, and see which notes a session used. |
| `cache-warm` | [`cache-warm/`](./cache-warm) (in this repo) | Mod that keeps a session's prompt cache warm while you're away and stops at a spending limit, so an idle period never costs more than one cold rewrite. |
| `engineering-jargon` | [`engineering-jargon/`](./engineering-jargon) (in this repo) | Steer coding agents with short engineering terms (red/green TDD, expand/contract, prove empirically); a method plus a glossary by lifecycle stage. |
| `project-wiki` | [`project-wiki/`](./project-wiki) (in this repo) | One wiki folder for each project: saves every document unchanged (Word, PDF, HTML, Excel, CSV, Markdown, text), cuts it into numbered pieces, compares versions, and picks the work up again in a new session. |
| `explain-this` | [`explain-this/`](./explain-this) (in this repo) | Map a code change of any size in the browser: what each part does, why, what it reaches and where to edit it, with every sentence linked to its code; makes short lessons with questions. |

Install a plugin with:

```
/plugin install agents-md@nev-dru
```

## The ctx tool

[`tools/ctx/`](./tools/ctx) holds the Go source of the program the `ctx` plugin runs.
It is not a plugin: the folder has its own README, tests and releases.

## Adding a plugin

Each plugin lives in its own repo with a `.claude-plugin/plugin.json`, or in a subfolder here with `"source": "./folder"`.
To list it here, add an entry to `.claude-plugin/marketplace.json`:

```json
{
  "name": "my-plugin",
  "source": { "source": "github", "repo": "nev-dru/my-plugin-repo" },
  "description": "What it does."
}
```
