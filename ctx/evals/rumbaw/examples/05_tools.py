"""Tools: let an agent read files but not change them."""

import asyncio

from rumba.core import Agent

reader = Agent("reader", allowed_tools=["Read", "Glob", "Grep"])
print(asyncio.run(reader.run("Summarize README.md in two sentences.")).text)
