# Architecture decisions

Each row is the whole record of one decision.

| ADR | Decision | Status |
|---|---|---|
| 0001 | Record architecture decisions in this file | Accepted |
| 0002 | Keep every package in one uv workspace | Accepted |
| 0003 | Share the `rumba` namespace between packages, with no `__init__.py` at its top | Accepted |
| 0004 | Require Python 3.12 | Accepted |
| 0005 | Drive the Claude Code command line, not the model's API | Accepted |
| 0006 | Make `Agent` a frozen dataclass | Accepted |
| 0007 | Expose async functions only | Accepted |
| 0008 | Exchange stream-json with Claude Code | Accepted |
| 0009 | Fill prompt variables when a session starts | Accepted |
| 0010 | Leave retries to the caller | Accepted |
| 0011 | Send the prompts of a session one at a time | Accepted |
| 0012 | Return the cost with every reply | Accepted |
| 0013 | Keep the examples live, with no recorded replies | Accepted |
| 0014 | Write CI reports only to paths the environment names | Accepted |
| 0015 | Let `Agent.run` open a session for a single prompt | Accepted |
| 0016 | Pass tool permissions through unchanged | Accepted |
| 0017 | Run one Claude Code process per `Agent.session` | Accepted |
| 0018 | Close a session's input to end it, and send no signal | Accepted |
| 0019 | Release all packages under one version | Accepted |
| 0020 | Store no transcripts | Proposed |
