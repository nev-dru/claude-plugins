"""Retry: try again when Claude Code ends early."""

import asyncio

from rumba.core import Agent


async def main() -> None:
    for attempt in range(3):
        try:
            print((await Agent("greeter").run("Say hello.")).text)
            return
        except RuntimeError:
            await asyncio.sleep(2**attempt)
    raise SystemExit("no reply after three attempts")


asyncio.run(main())
