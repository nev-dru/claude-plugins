"""Instructions: give an agent a standing role."""

import asyncio

from rumba.core import Agent

critic = Agent("critic", instructions="You review text. Answer with one weakness and nothing else.")
print(asyncio.run(critic.run("Our tool is fast, simple and powerful.")).text)
