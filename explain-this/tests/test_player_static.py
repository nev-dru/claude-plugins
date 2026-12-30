import re
import shutil
import subprocess
from pathlib import Path

import pytest

PLAYER = Path(__file__).resolve().parents[1] / "player"
CSP = (
    "default-src 'none'; script-src 'self' file:; style-src 'self' file:; img-src 'self' data: file:; "
    "media-src 'self' file:; font-src 'self' file:; connect-src 'self'; base-uri 'none'; "
    "form-action 'none'"
)


def test_index_has_exact_csp_and_local_classic_scripts() -> None:
    html = (PLAYER / "index.html").read_text()
    assert f'<meta http-equiv="Content-Security-Policy" content="{CSP}">' in html
    scripts = re.findall(r'<script src="([^"]+)"></script>', html)
    assert scripts == ["lesson.js", "grading.js", "events.js", "glossary.js", "player.js", "questions.js"]
    assert 'type="module"' not in html


@pytest.mark.parametrize(
    "name",
    ["index.html", "player.css", "grading.js", "events.js", "glossary.js", "player.js", "questions.js"],
)
def test_no_remote_urls_or_inline_code(name: str) -> None:
    text = (PLAYER / name).read_text()
    assert not re.search(r"https?://", text), f"remote URL in {name}"
    if name == "index.html":
        assert "<style" not in text and " style=" not in text and not re.search(r"\son[a-z]+=", text)
        assert not re.search(r"<script>(?!</script>)", text)


def test_player_js_uses_no_inner_html_for_lesson_text() -> None:
    js = (PLAYER / "player.js").read_text()
    # innerHTML is allowed only for build-rendered, pre-escaped code lines.
    assert js.count(".innerHTML") == 1 and "src.innerHTML = html" in js


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("name", ["grading.js", "events.js", "glossary.js", "player.js", "questions.js"])
def test_js_parses(name: str) -> None:
    proc = subprocess.run(
        ["node", "--check", str(PLAYER / name)], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr


def test_index_declares_an_inline_favicon() -> None:
    assert '<link rel="icon" href="data:,">' in (PLAYER / "index.html").read_text()
