"""Asking the model through the reader's own Claude Code. Intent: someone with only Claude Code can use the
plugin, so a call takes no key and no library of its own; it says what it cost, at the prices shown before the
reader said yes; and why Claude Code gave no answer reaches the reader. The real program is run, against a
stand-in for the API it asks."""

import json
import os
import shutil
from pathlib import Path

import pytest

from explain_this.claude import MODELS, PROGRAM, ClaudeAsker, ClaudeError
from explain_this.llm import Ask
from tests.messages_api import INPUT_TOKENS, OUTPUT_TOKENS, messages_api

CLAUDE = shutil.which("claude")
with_claude_code = pytest.mark.skipif(CLAUDE is None, reason="Claude Code not installed")
SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "files": {"type": "integer"}},
    "required": ["title", "files"],
}
ANSWER = {"title": "Coupons at checkout", "files": 9}


def ask(tier: str = "medium") -> Ask:
    return Ask("map_areas", tier, "Sort the files into areas.", "shop/checkout.py: 12 lines", SCHEMA)


@pytest.fixture
def claude_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The Claude Code installed here, as someone who never signed in would have it. Gives its settings
    folder."""
    for name in [n for n in os.environ if n.startswith(("ANTHROPIC_", "CLAUDE"))]:
        monkeypatch.delenv(name)
    settings = tmp_path / "home" / ".claude"
    settings.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(settings.parent))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(settings))
    monkeypatch.setenv(PROGRAM, str(CLAUDE))
    return settings


@with_claude_code
@pytest.mark.parametrize("tier", ["small", "medium", "large"])
def test_a_call_costs_what_its_price_was_worked_out_from(
    claude_code: Path, monkeypatch: pytest.MonkeyPatch, tier: str
) -> None:
    """Claude Code prices a call by its own table, which is right for the models it asks."""
    model = MODELS[tier]
    with messages_api(ANSWER) as api:
        for name, value in api.environment().items():
            monkeypatch.setenv(name, value)
        answer = ClaudeAsker()(ask(tier))
    assert json.loads(answer.content) == ANSWER
    assert (answer.input_tokens, answer.output_tokens) == (INPUT_TOKENS, OUTPUT_TOKENS)
    assert model.name in answer.model
    expected = (INPUT_TOKENS * model.input_per_mtok + OUTPUT_TOKENS * model.output_per_mtok) / 1e6
    assert answer.cost_usd == pytest.approx(expected)
    [request] = api.requests
    assert request["output_config"]["effort"] == model.effort


@with_claude_code
def test_only_the_request_is_sent_whatever_the_reader_has_set_up(
    claude_code: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The price counts the prompt and the code shown. A reader's CLAUDE.md, hooks and tools would add to it
    and change the answer, and the repository's path is nobody's business."""
    (claude_code / "CLAUDE.md").write_text("Answer in Latin.")
    ran = tmp_path / "hook-ran"
    hook = {"hooks": [{"type": "command", "command": f"touch '{ran}'"}]}
    (claude_code / "settings.json").write_text(json.dumps({"hooks": {"UserPromptSubmit": [hook]}}))
    monkeypatch.setenv("CLAUDE_CODE_EFFORT_LEVEL", "max")
    with messages_api(ANSWER) as api:
        for name, value in api.environment().items():
            monkeypatch.setenv(name, value)
        ClaudeAsker()(ask())
    [request] = api.requests
    sent = json.dumps(request)
    assert ask().system in sent and ask().user in sent
    assert "Latin" not in sent and not ran.exists()
    assert str(Path.cwd()) not in sent
    assert "cache_control" not in sent  # a stored prompt costs more, and no later call reads it
    assert request["output_config"]["effort"] == "medium"
    assert "Bash" not in [tool["name"] for tool in request["tools"]]


@with_claude_code
def test_the_advisor_the_reader_has_set_is_not_asked(
    claude_code: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reported flaw: with `advisorModel` set, a lesson shown as $1.47 at most cost $2.33, because some of
    its calls also asked the advisor. Claude Code retires the advisor in January 2027, except for those who
    set the variable below."""
    (claude_code / "settings.json").write_text(json.dumps({"advisorModel": "fable"}))
    monkeypatch.setenv("CLAUDE_CODE_ENABLE_DEPRECATED_ADVISOR", "1")
    with messages_api(ANSWER) as api:
        for name, value in api.environment().items():
            monkeypatch.setenv(name, value)
        ClaudeAsker()(ask())
    [request] = api.requests
    assert "StructuredOutput" in [tool["name"] for tool in request["tools"]]
    assert "advisor" not in json.dumps(request["tools"])


@with_claude_code
def test_an_answer_of_the_wrong_shape_is_left_to_the_stage_to_ask_again(
    claude_code: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Claude Code gives up on it after a few tries of its own, which were paid for."""
    with messages_api({"title": "no count of files"}) as api:
        for name, value in api.environment().items():
            monkeypatch.setenv(name, value)
        answer = ClaudeAsker()(ask())
    assert "files" not in answer.content
    assert answer.cost_usd > 0


@with_claude_code
def test_a_reader_who_is_not_signed_in_is_told_so(claude_code: Path) -> None:
    with pytest.raises(ClaudeError, match=r"Not logged in"):
        ClaudeAsker()(ask())


def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    program = tmp_path / "claude"
    program.write_text(f"#!/bin/sh\n{script}\n")
    program.chmod(0o755)
    monkeypatch.setenv(PROGRAM, str(program))


def test_a_claude_code_too_old_for_a_flag_is_named_as_the_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stand_in(tmp_path, monkeypatch, "echo \"error: unknown option '--safe-mode'\" >&2; exit 1")
    with pytest.raises(ClaudeError, match=r"unknown option '--safe-mode' .*recent version"):
        ClaudeAsker()(ask())


@pytest.mark.parametrize("outlives", [True, False])
def test_ctrl_c_ends_a_call_unless_it_is_to_be_waited_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outlives: bool
) -> None:
    """A terminal sends Ctrl+C to the process group of the command it runs: `serve` waits for calls already
    made, so theirs must be another one."""
    stand_in(tmp_path, monkeypatch, 'printf \'{"result": "%s"}\' "$(ps -o pgid= -p $$)"')
    answer = ClaudeAsker(outlive_interrupt=outlives)(ask())
    assert (int(answer.content) != os.getpgrp()) == outlives
