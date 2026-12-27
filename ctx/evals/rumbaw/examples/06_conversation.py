"""Conversation: send two prompts in one session."""

import asyncio

from rumba.core import Agent


async def main() -> None:
    async with Agent("tutor").session() as session:
        await session.send("Pick a sorting algorithm and explain it in one sentence.")
        print((await session.send("Now give its worst case.")).text)


asyncio.run(main())
