"""Hello: send one prompt and print the reply."""

import asyncio

from rumba.core import Agent

reply = asyncio.run(Agent("greeter").run("Say hello in one line."))
print(reply.text)
