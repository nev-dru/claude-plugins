"""Timeout: give up on a reply after a minute."""

import asyncio

from rumba.core import Agent


async def main() -> None:
    async with asyncio.timeout(60):
        print((await Agent("poet").run("Write a haiku about queues.")).text)


asyncio.run(main())
