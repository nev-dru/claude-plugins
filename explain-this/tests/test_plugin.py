"""The /explain-this command for Claude Code, up to where a model would be asked. Intent: "It shows the scope
line, calls and highest cost and gets a yes before any model call, runs explain.py with flags"; it "opens the
change map without leaving the chat"; "line comments return to the session". The launcher's first run is
tested in test_launcher.py. What Claude does with the instructions is not tested here."""

import os
import re
import signal
import subprocess
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from fnmatch import fnmatchcase
from pathlib import Path

import pytest

from explain_this.cli import build_parser
from tests.area_fakes import two_areas
from tests.cdp import ROOT
from tests.map_fakes import SESSION_WORDS, draw, map_shop, route
from tests.plannotator_fake import Plannotator
from tests.test_turn import start

LAUNCHER = "bin/explain-this"  # Claude Code puts a plugin's bin/ on the PATH of its Bash tool
SKILL = (ROOT / "skills" / "explain-this" / "SKILL.md").read_text()
COMMANDS = re.findall(r"^```\n(.+)\n```$", SKILL, re.MULTILINE)
SCRIPTS = [command for command in COMMANDS if command.split()[0] == Path(LAUNCHER).name]
RULES = re.findall(r"Bash\((.+?)\)", next(x for x in SKILL.splitlines() if x.startswith("allowed-tools:")))
FILLED_IN = {"RANGE": "main..HEAD", "FILE": "/tmp/reasons.md", "SLUG": "map-wip"}


def typed(command: str) -> list[str]:
    """The words after the launcher, with the user's values in place of the capitals."""
    return [FILLED_IN.get(word, word) for word in command.split()[1:]]


def test_the_skill_only_gives_commands_the_script_takes() -> None:
    parsed = {command.split()[1]: [] for command in SCRIPTS}
    for command in SCRIPTS:
        parsed[command.split()[1]].append(build_parser().parse_args(typed(command)))
    assert sorted(parsed) == ["comments", "map", "serve"]
    asked, drawn = parsed["map"]
    assert asked.price and not asked.yes
    assert drawn.yes and not drawn.price and drawn.open is False
    assert {(m.range, m.reasons) for m in (asked, drawn)} == {("main..HEAD", "/tmp/reasons.md")}
    assert parsed["serve"][0].map_slug == "map-wip" and parsed["serve"][0].open


def test_claude_code_asks_about_the_one_command_that_spends_and_no_other() -> None:
    """Besides the question in the chat: a command the skill's own rules allow runs without one."""
    free = [any(fnmatchcase(command, rule) for rule in RULES) for command in COMMANDS]
    assert [typed(c)[:2] for c, allowed in zip(COMMANDS, free, strict=True) if not allowed] == [
        ["map", "--yes"]
    ]


def test_from_any_folder_the_command_prices_the_change_of_that_repository(tmp_path: Path) -> None:
    repo, _ = map_shop(tmp_path)
    command = "explain-this map --price --repo ."
    path = f"{(ROOT / LAUNCHER).parent}{os.pathsep}{os.environ['PATH']}"
    done = subprocess.run(
        ["sh", "-c", command],
        cwd=repo / "shop",
        env={**os.environ, "PATH": path},
        capture_output=True,
        text=True,
        check=False,
    )
    scope, cost = done.stdout.splitlines()
    assert done.returncode == 0, done.stderr
    assert scope.startswith("Explaining commit ") and ": 9 file(s), " in scope
    assert cost.startswith("Change map: up to 4 model calls, ") and "highest $" in cost


def test_a_price_asks_the_model_nothing_and_a_map_already_paid_for_is_free(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The reasons are part of what the model is asked, so the price is of the map that carries them."""
    repo, conn = map_shop(tmp_path)
    reasons = tmp_path / "reasons.md"
    reasons.write_text(SESSION_WORDS)
    with_reasons = ("--reasons", str(reasons))
    code, requests = draw(repo, route(conn), "--price", *with_reasons)
    assert (code, requests) == (0, []) and "up to 4 model calls" in capsys.readouterr().out
    assert draw(repo, route(conn, "session"), "--yes", *with_reasons)[0] == 0
    capsys.readouterr()
    assert draw(repo, route(conn), "--price", *with_reasons) == (0, [])
    assert "no model call is needed" in capsys.readouterr().out
    draw(repo, route(conn), "--price")
    without_reasons = capsys.readouterr().out
    assert "highest $" in without_reasons and "no model call is needed" not in without_reasons


# -- opening the map ------------------------------------------------------------------------------------
@contextmanager
def running(repo: Path, *args: str) -> Iterator[subprocess.Popen[str]]:
    """An explain.py command that is gone when the block ends, also when the test fails: `serve` and
    `comments` wait for ever, and a server left behind keeps its port."""
    process = start(repo, *args)
    try:
        yield process
    finally:
        process.kill()
        process.wait()


@contextmanager
def serving(repo: Path, *args: str, ends_with: signal.Signals = signal.SIGINT) -> Iterator[str]:
    """`explain.py serve` on the map `shop`, as a session runs it. Gives the address it prints for the map."""
    with running(repo, "serve", "--map-slug", "shop", *args) as process:
        assert process.stdout is not None
        process.stdout.readline()  # where the lessons are served from
        try:
            yield process.stdout.readline().removeprefix("change map: ").strip()
        finally:
            process.send_signal(ends_with)
            process.communicate(timeout=20)


def test_the_map_opens_from_a_server_also_while_another_has_the_usual_port(tmp_path: Path) -> None:
    repo, _ = two_areas(tmp_path)
    with serving(repo) as first, serving(repo) as second:
        assert first != second
        for address in (first, second):
            with urllib.request.urlopen(address, timeout=20) as page:
                assert "<title>explain-this change map</title>" in page.read().decode()


def test_a_server_ended_by_the_session_ends_the_review_it_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Intent: "line comments return to the session". Claude Code ends its background commands with SIGTERM,
    and a review that outlived its server would take comments that reach nobody."""
    plannotator = Plannotator(tmp_path, monkeypatch)
    repo, _ = two_areas(tmp_path)
    with serving(repo, ends_with=signal.SIGTERM) as address:
        ours = address.removesuffix("/shop/index.html")
        headers = {"Origin": ours, "Content-Type": "application/json"}
        area = b'{"map": "shop", "area": "a1"}'
        press = urllib.request.Request(f"{ours}/api/comments/start", area, headers)
        with urllib.request.urlopen(press, timeout=20) as answer:
            assert answer.status == 200
        assert plannotator.shows()
    plannotator.wait_until_ended()


def test_a_port_asked_for_and_taken_is_named_and_so_is_a_map_that_is_not_there(tmp_path: Path) -> None:
    repo, _ = two_areas(tmp_path)
    with serving(repo) as address:
        port = address.split(":")[2].split("/")[0]
        with running(repo, "serve", "--port", port) as taken:
            _, said = taken.communicate(timeout=20)
        assert taken.returncode == 2 and said.startswith(f"cannot serve on port {port}: ")
    with running(repo, "serve", "--map-slug", "map-gone") as lost:
        _, said = lost.communicate(timeout=20)
    assert lost.returncode == 2 and "no change map named map-gone" in said
