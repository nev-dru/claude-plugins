import socket
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from explain_this.claude import PROGRAM

if TYPE_CHECKING:
    from tests.cdp import Browser


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing but the model may touch the network, and tests never may."""
    real_connect = socket.socket.connect

    def guarded(self: socket.socket, address: object) -> None:
        host = address[0] if isinstance(address, tuple) else None
        if self.family in (socket.AF_INET, socket.AF_INET6) and host not in ("127.0.0.1", "::1", "localhost"):
            raise RuntimeError(f"network access attempted in a test: {address!r}")
        real_connect(self, address)  # type: ignore[arg-type]

    monkeypatch.setattr(socket.socket, "connect", guarded)


@pytest.fixture(autouse=True)
def _explain_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    home = tmp_path / "explain-home"
    monkeypatch.setenv("EXPLAIN_THIS_HOME", str(home))
    yield home


@pytest.fixture(autouse=True)
def _no_live_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_no_network` cannot see into an explain.py a test starts as its own process, nor into the `claude`
    that makes the live calls: name one that is not there."""
    monkeypatch.setenv(PROGRAM, "/nonexistent/claude")


@pytest.fixture
def lesson_dir(tmp_path: Path) -> Path:
    """The sample lesson, built into this test's EXPLAIN_THIS_HOME as `python-ast`."""
    from tests.sample import build_sample, sample_lesson

    return build_sample(tmp_path, sample_lesson(), "python-ast")


@pytest.fixture
def browser(tmp_path: Path) -> Iterator["Browser"]:
    """A headless Chrome driven over the DevTools pipe (tests/cdp.py)."""
    from tests.cdp import CHROME, Browser

    if not CHROME.exists():
        pytest.skip("Google Chrome not installed")
    b = Browser(tmp_path / "profile")
    yield b
    b.close()
