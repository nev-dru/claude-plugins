"""Cost: add up what several replies cost."""

import asyncio

from rumba.core import Agent


async def main() -> None:
    replies = [await Agent("namer").run(f"Name a {thing}.") for thing in ("lake", "gas")]
    print(f"${sum(reply.cost_usd for reply in replies):.4f}")


asyncio.run(main())
