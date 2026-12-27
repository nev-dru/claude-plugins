"""Working directory: point an agent at another folder."""

import asyncio
import sys

from rumba.core import Agent

guide = Agent("guide", cwd=sys.argv[1], allowed_tools=["Read", "Glob"])
print(asyncio.run(guide.run("What is this folder for?")).text)
