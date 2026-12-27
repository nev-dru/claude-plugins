"""Model choice: ask two models the same question."""

import asyncio

from rumba.core import Agent


async def main() -> None:
    for model in ("haiku", "sonnet"):
        reply = await Agent(model, model=model).run("Name one use of a bloom filter.")
        print(f"{model}: {reply.text}")


asyncio.run(main())
