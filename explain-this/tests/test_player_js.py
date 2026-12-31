import shutil
import subprocess
from pathlib import Path

import pytest

PLAYER = Path(__file__).resolve().parents[1] / "player"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_player_js_unit_tests() -> None:
    files = sorted(str(f) for f in (PLAYER / "tests").glob("*.test.cjs"))
    proc = subprocess.run(["node", "--test", *files], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
