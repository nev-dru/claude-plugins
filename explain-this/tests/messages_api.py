"""A stand-in for the Messages API on 127.0.0.1, which the real Claude Code can be pointed at. It gives every
request the same answer and keeps what it was sent."""

import json
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

INPUT_TOKENS = 1000
OUTPUT_TOKENS = 40


@dataclass
class MessagesApi:
    answer: dict[str, Any]  # the input of the StructuredOutput tool, through which Claude Code asks for JSON
    port: int = 0
    requests: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    def environment(self) -> dict[str, str]:
        """What makes a Claude Code ask here, signed in with a made-up key, and nowhere else."""
        return {
            "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{self.port}",
            "ANTHROPIC_API_KEY": "sk-ant-made-up",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }

    def events(self, request: dict[str, Any]) -> list[dict[str, Any]]:
        block = {"type": "tool_use", "id": "toolu_1", "name": "StructuredOutput", "input": {}}
        delta = {"type": "input_json_delta", "partial_json": json.dumps(self.answer)}
        message = {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": request["model"],
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {"input_tokens": INPUT_TOKENS, "output_tokens": 1},
        }
        return [
            {"type": "message_start", "message": message},
            {"type": "content_block_start", "index": 0, "content_block": block},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": "tool_use", "stop_sequence": None},
                "usage": {"output_tokens": OUTPUT_TOKENS},
            },
            {"type": "message_stop"},
        ]


@contextmanager
def messages_api(answer: dict[str, Any]) -> Generator[MessagesApi]:
    api = MessagesApi(answer)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            api.requests.append(request)
            events = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in api.events(request))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(events)))
            self.end_headers()
            self.wfile.write(events.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    api.port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield api
    finally:
        server.shutdown()
        server.server_close()
