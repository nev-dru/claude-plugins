"""Vote: take the answer most agents give."""

import asyncio
from collections import Counter

from rumba.core import Agent


async def main() -> None:
    voter = Agent("voter", instructions="Reply yes or no.")
    replies = await asyncio.gather(*(voter.run("Is 221 a prime number?") for _ in range(3)))
    print(Counter(reply.text.strip().lower() for reply in replies).most_common(1)[0][0])


asyncio.run(main())
