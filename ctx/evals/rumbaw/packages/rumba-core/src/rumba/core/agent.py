import asyncio
import json
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Reply:
    text: str
    cost_usd: float


class Session:
    def __init__(self, process: asyncio.subprocess.Process) -> None:
        self._process = process

    async def send(self, prompt: str) -> Reply:
        message = {"type": "user", "message": {"role": "user", "content": prompt}}
        self._process.stdin.write(json.dumps(message).encode() + b"\n")
        await self._process.stdin.drain()
        async for line in self._process.stdout:
            event = json.loads(line)
            if event["type"] == "result":
                return Reply(event.get("result", ""), event["total_cost_usd"])
        raise RuntimeError("Claude Code ended before it replied")


@dataclass(frozen=True)
class Agent:
    name: str
    instructions: str = ""
    variables: Mapping[str, str] = field(default_factory=dict)
    model: str | None = None
    max_turns: int | None = None
    allowed_tools: Sequence[str] = ()
    cwd: str | None = None

    def command(self) -> list[str]:
        command = ["claude", "-p", "--verbose", "--input-format", "stream-json", "--output-format", "stream-json"]
        if self.instructions:
            command += ["--append-system-prompt", self.instructions.format_map(self.variables)]
        if self.model:
            command += ["--model", self.model]
        if self.max_turns:
            command += ["--max-turns", str(self.max_turns)]
        if self.allowed_tools:
            command += ["--allowedTools", ",".join(self.allowed_tools)]
        return command

    @asynccontextmanager
    async def session(self) -> AsyncIterator[Session]:
        pipe = asyncio.subprocess.PIPE
        process = await asyncio.create_subprocess_exec(*self.command(), stdin=pipe, stdout=pipe, cwd=self.cwd)
        try:
            yield Session(process)
        finally:
            process.stdin.close()
            await process.wait()

    async def run(self, prompt: str) -> Reply:
        async with self.session() as session:
            return await session.send(prompt)
