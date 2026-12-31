"""Headless Chrome smoke test: the built player runs from disk (file://) under its strict CSP."""

import subprocess
from pathlib import Path

import pytest

from explain_this.build_lesson import build
from explain_this.models import ConceptMap
from tests.lesson_factory import make_store_and_lesson

CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


@pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome not installed")
def test_player_renders_from_disk_under_csp(tmp_path: Path) -> None:
    repo, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    folder = build(conn, repo, lesson, ConceptMap.model_validate(concepts), "smoke", run_checks=False)
    page = folder / "index.html"
    proc = subprocess.run(
        [
            str(CHROME),
            "--headless=new",
            "--disable-gpu",
            "--enable-logging=stderr",
            "--v=0",
            "--virtual-time-budget=3000",
            "--dump-dom",
            page.as_uri(),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert "<h2>Adding discounts to checkout</h2>" in proc.stdout, proc.stderr[-1500:]
    assert proc.stdout.count('class="line"') > 10
    assert "Content Security Policy" not in proc.stderr
