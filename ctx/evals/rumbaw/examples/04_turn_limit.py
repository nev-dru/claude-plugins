"""Turn limit: stop an agent after a few turns."""

import asyncio

from rumba.core import Agent

scout = Agent("scout", max_turns=3, allowed_tools=["Read", "Glob"])
print(asyncio.run(scout.run("Which file here is the largest?")).text)
