"""Review loop: revise a draft until the reviewer accepts it."""

import asyncio

from rumba.core import Agent


async def main() -> None:
    reviewer = Agent("reviewer", instructions="Reply OK, or name one problem.")
    async with Agent("writer").session() as writer:
        draft = await writer.send("Write a one-line slogan for a library.")
        for _ in range(3):
            review = await reviewer.run(draft.text)
            if review.text.strip() == "OK":
                break
            draft = await writer.send(f"Fix this: {review.text}")
    print(draft.text)


asyncio.run(main())
