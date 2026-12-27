"""Triage: send a bug report to the agent that fits it."""

import asyncio

from rumba.core import Agent

AGENTS = {
    "crash": Agent("debugger", instructions="Name the likely cause of the crash."),
    "docs": Agent("editor", instructions="Suggest the corrected sentence."),
}


async def main() -> None:
    report = "The README tells you to run `start`, but the command is `serve`."
    sorter = Agent("sorter", instructions="Reply with one word: crash or docs.")
    kind = (await sorter.run(report)).text.strip().lower()
    print((await AGENTS[kind].run(report)).text)


asyncio.run(main())
