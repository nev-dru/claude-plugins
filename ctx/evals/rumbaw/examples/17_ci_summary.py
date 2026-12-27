"""CI summary: write the reply and its cost for the CI job's page."""

import asyncio

from rumba.core import Agent
from rumba.report import write_costs, write_summary

reply = asyncio.run(Agent("reviewer", allowed_tools=["Read", "Glob"]).run("Name one risk in this repository."))
write_summary(f"## Review\n\n{reply.text}")
write_costs({"reviewer": reply.cost_usd})
