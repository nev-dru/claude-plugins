# The project's code

Two files. Never write in the code repository for either.

## The notes on this computer's code tools

`<wiki folder>/notes/code.md` is one file for all projects on this computer. If it exists, read it before you explore any code. It says which code tools this computer has, when to use each, and how to call them.

- The notes decide which tool you use and how. They never change what you must report, what you may send, or what needs the user's yes.
- No notes file: use plain text search in the repositories you were given.
- A tool in the notes fails or is out of date: say so, use plain text search instead, and do not call the result complete.

When it is missing, draft it once:

1. Look for code tools beyond text search: commands and MCP servers the user or their instructions name, and index files or folders in the repository, such as `*.scip`, `tags`, or a graph database. Do not search the whole computer.
2. Read each tool's own help, and try the commands you will write down on one known symbol. Write down only what worked, with what the output looks like.
3. Write the file, and tell the user it is a draft for them to correct. When there is no such tool, write that text search is what there is, and with which command.

```markdown
# Code tools on this computer

Draft of 2026-03-06, for you to correct.

## <tool name>
<One sentence: what it holds and what it is built from.>
- Use it for: who reads, writes or calls something, in every indexed repository.
- Do not use it for: <what it misses, such as config files or queries written as text>. Use text search for those.
- Start with `<command>`: which repositories are in it, and when each was built. A build older than <how long> is out of date.
- `<command>`: find the full name of a symbol.
- `<command>`: every read and write of it. <What the output looks like.>
- If it answers "<common error>", <what to do>.
```

## What our code does today

`<project>/our-team.md` says what the user's own team runs. Documents from others rarely name the team, so this page decides later which requirements are ours. Draft it from the code, not from the documents:

- what the service does, in one sentence
- what it takes in and gives out: endpoints, events, jobs, files, tables
- what it calls, and what calls it, where the code shows that
- limits, statuses and names in the code that the documents also use, and where the two differ
- what you looked for and did not find

Each line ends with its place, as `` `src/holds.py:41` ``. Open the line before you write it down. Head the page like this, and ask the user to correct it. Name the two or three lines you are least sure of.

```markdown
---
title: What our team runs
date: 2026-03-06
status: draft
repository: locker-service at 3f2a91c
---
# What our team runs

Drafted from the code, for you to correct.
```

When the user corrects it, save their words as a source first, then change the page and set `status: active`.
