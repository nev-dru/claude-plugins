# rumbaw

Rumba runs Claude Code agents from Python: describe an agent, open a session, send prompts.

```python
import asyncio

from rumba.core import Agent

reply = asyncio.run(Agent("greeter").run("Say hello in one line."))
print(reply.text)
```

- `packages/` holds the workspace's Python packages.
- `examples/` holds live scripts. Each one starts Claude Code and uses your own sign-in.
- `docs/ci.md` covers running agents in GitHub Actions and GitLab CI.
- `docs/adr/index.md` records the design decisions.

Set up with `uv sync`, then run an example with `uv run examples/01_hello.py`.
