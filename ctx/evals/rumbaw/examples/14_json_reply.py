"""JSON reply: parse structured data from an agent."""

import asyncio
import json

from rumba.core import Agent

extractor = Agent("extractor", instructions="Reply with one JSON object and no other text.")
reply = asyncio.run(extractor.run('Give "city" and "year" from: The 1900 Games were held in Paris.'))
print(json.loads(reply.text)["city"])
