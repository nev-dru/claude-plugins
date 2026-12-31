"""Live model calls: each one runs the reader's own Claude Code once (`claude -p`), so it uses the account
they are signed in to and needs no key of its own."""

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Any

from explain_this.llm import Answer, Ask

PROGRAM = "EXPLAIN_THIS_CLAUDE"  # names the claude program to run, when it is not the one on PATH
_LONGEST_CALL = 900  # seconds
_NO_VALID_ANSWER = "error_max_structured_output_retries"
_INPUT = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


class ClaudeError(RuntimeError):
    """Claude Code gave no answer, for a reason that would stop the next call too."""


@dataclass(frozen=True)
class Model:
    name: str  # Claude Code's own name for its newest model of this size, on whichever provider it uses
    effort: str
    input_per_mtok: float  # USD, list price
    output_per_mtok: float


MODELS = {
    "small": Model("haiku", "low", 0.10, 0.50),
    "medium": Model("sonnet", "medium", 2.00, 10.00),
    "large": Model("opus", "high", 4.00, 20.00),
}


def _program() -> str:
    # Claude Code names its own file to what it starts, whose PATH may not hold it.
    found = os.environ.get(PROGRAM) or shutil.which("claude") or os.environ.get("CLAUDE_CODE_EXECPATH")
    if not found:
        raise ClaudeError("Claude Code is not installed: no `claude` program on PATH")
    return found


def _command(ask: Ask) -> list[str]:
    model = MODELS[ask.tier]
    return [
        _program(),
        "--print",
        # The reader's sign-in and provider, without their hooks, plugins, MCP servers and CLAUDE.md files.
        "--safe-mode",
        "--no-session-persistence",
        *("--tools", ""),
        *("--model", model.name),
        *("--effort", model.effort),
        *("--system-prompt", ask.system),
        *("--json-schema", json.dumps(ask.schema)),
        *("--output-format", "json"),
    ]


def _environment() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_EFFORT_LEVEL"}  # it outranks --effort
    return {
        **env,
        # A call is never continued, so storing its prompt for a next one would only cost more.
        "DISABLE_PROMPT_CACHING": "1",
        # The reader's `advisorModel` holds even under --safe-mode, and a call that asks that model costs
        # several times the price of ours.
        "CLAUDE_CODE_DISABLE_ADVISOR_TOOL": "1",
    }


def _result(done: "subprocess.CompletedProcess[str]") -> dict[str, Any]:
    try:
        result = json.loads(done.stdout)
    except json.JSONDecodeError:
        result = None
    if not isinstance(result, dict):  # it never got as far as a call, such as on a flag it does not know
        said = (done.stderr.strip() or done.stdout.strip() or f"exit code {done.returncode}").splitlines()[0]
        raise ClaudeError(f"Claude Code could not be asked: {said} (explain-this needs a recent version)")
    return result  # pyright: ignore[reportUnknownVariableType]


def _answer(result: dict[str, Any]) -> Answer:
    unusable = result.get("subtype") == _NO_VALID_ANSWER
    if result.get("is_error") and not unusable:
        said = str(result.get("result") or result.get("subtype") or "no reason given").splitlines()[0]
        raise ClaudeError(f"Claude Code answered: {said}")
    structured = result.get("structured_output")
    return Answer(
        str(result.get("result", "")) if structured is None else json.dumps(structured),
        next(iter(result.get("modelUsage", {})), "claude"),
        sum(result.get("usage", {}).get(kind, 0) for kind in _INPUT),
        result.get("usage", {}).get("output_tokens", 0),
        result.get("total_cost_usd", 0.0),
    )


class ClaudeAsker:
    """`outlive_interrupt` keeps a call going when Ctrl+C is pressed in the terminal, which otherwise reaches
    every program started from it."""

    def __init__(self, outlive_interrupt: bool = False) -> None:
        self._own_session = outlive_interrupt

    def __call__(self, ask: Ask) -> Answer:
        command = _command(ask)
        # Claude Code tells the model which folder it runs in: an empty one, not the repository's path.
        with tempfile.TemporaryDirectory(prefix="explain-this-") as nowhere:
            try:
                done = subprocess.run(
                    command,
                    input=ask.user,
                    capture_output=True,
                    encoding="utf-8",
                    cwd=nowhere,
                    env=_environment(),
                    timeout=_LONGEST_CALL,
                    start_new_session=self._own_session,
                )
            except subprocess.TimeoutExpired as exc:
                raise ClaudeError(f"Claude Code gave no answer in {_LONGEST_CALL // 60} minutes") from exc
            except OSError as exc:
                raise ClaudeError(f"Claude Code could not be started: {exc}") from exc
        return _answer(_result(done))
