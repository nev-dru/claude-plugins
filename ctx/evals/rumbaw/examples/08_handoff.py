"""Handoff: pass one agent's reply to the next."""

import asyncio

from rumba.core import Agent


async def main() -> None:
    outline = await Agent("planner").run("Outline a note about code review in three points.")
    print((await Agent("writer").run(f"Write the note from this outline:\n{outline.text}")).text)


asyncio.run(main())
