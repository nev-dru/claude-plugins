"""What the question screens show first: no starting order or place gives an answer away."""

from pathlib import Path

import pytest

from tests.cdp import CHROME, Browser

pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome not installed")

SOLVED = [
    "Parse the file with ast",
    "Collect resolvable imports",
    "Add imports edges",
    "Link base classes",
]


@pytest.fixture
def lesson(lesson_dir: Path, browser: Browser) -> Browser:
    """The sample lesson, open, with Math.random on a fixed seed so a failure repeats."""
    browser.open((lesson_dir / "index.html").as_uri())
    browser.js(
        "(() => { let s = 1;"
        " Math.random = () => { s = (s * 16807) % 2147483647; return s / 2147483647; }; })()"
    )
    return browser


def test_the_order_screen_never_opens_solved_or_exactly_reversed(lesson: Browser) -> None:
    for _ in range(100):
        lesson.js("ExplainPlayer.go('questions', 2)")
        shown = lesson.js("[...document.querySelectorAll('.order li span')].map(s => s.textContent)")
        assert sorted(shown) == sorted(SOLVED)
        assert shown not in (SOLVED, SOLVED[::-1])


def test_the_right_option_is_shown_in_every_place(lesson: Browser) -> None:
    places = set()
    for _ in range(30):
        lesson.js("ExplainPlayer.go('questions', 3)")
        options = lesson.js(
            "[...document.querySelectorAll('.choice')].map(label => label.textContent.trim())"
        )
        places.add(options.index("Two inherits edges, each with confidence 0.5"))
    assert places == {0, 1, 2}
