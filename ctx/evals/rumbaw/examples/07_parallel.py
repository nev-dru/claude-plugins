"""Parallel agents: run three prompts at the same time."""

import asyncio

from rumba.core import Agent


async def main() -> None:
    namer = Agent("namer")
    replies = await asyncio.gather(*(namer.run(f"Name a {thing}.") for thing in ("river", "metal", "tree")))
    print([reply.text for reply in replies])


asyncio.run(main())
