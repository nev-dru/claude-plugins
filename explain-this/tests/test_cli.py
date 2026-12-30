import json
import socket

import pytest

from explain_this.claude import ClaudeAsker, ClaudeError
from explain_this.cli import main
from explain_this.llm import Ask
from tests.cdp import ROOT


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    assert capsys.readouterr().out == f"explain-this {manifest['version']}\n"


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage:" in capsys.readouterr().out


def test_network_is_blocked_in_tests() -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    with pytest.raises(RuntimeError, match="network access attempted"):
        s.connect(("10.255.255.1", 9))
    s.close()


def test_a_live_model_is_out_of_reach_in_tests_and_in_the_processes_they_start() -> None:
    with pytest.raises(ClaudeError, match="could not be started"):
        ClaudeAsker()(Ask("questions", "medium", "system", "user", {}))
