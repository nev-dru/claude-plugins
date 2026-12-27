"""Shared context: two agents fill their instructions from the same prompt variables."""

import asyncio

from rumba.core import Agent

CONTEXT = {"product": "a bicycle rental app", "audience": "first-time riders"}


async def main() -> None:
    writer = Agent("writer", instructions="You write for {audience} of {product}.", variables=CONTEXT)
    editor = Agent("editor", instructions="Cut anything {audience} of {product} do not need.", variables=CONTEXT)
    draft = await writer.run("Write a welcome message.")
    print((await editor.run(draft.text)).text)


asyncio.run(main())
