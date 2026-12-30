"""End-to-end: drive the sample lesson in headless Chrome, served and from disk."""

import threading
import time
from pathlib import Path

import pytest

from explain_this.paths import project_id
from explain_this.server import make_server
from explain_this.store.db import open_learner
from tests.cdp import CHROME, Browser, answer, click
from tests.sample import REPO

pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome not installed")


def test_served_lesson_records_every_format(lesson_dir: Path, tmp_path: Path, browser: Browser) -> None:
    srv = make_server(lesson_dir.parent, project_id(tmp_path / REPO), port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        browser.open(f"http://127.0.0.1:{srv.server_address[1]}/python-ast/index.html")
        click(browser, "Start")
        # pre-question (multiple choice): no reveal
        browser.js("document.querySelector('input[name=choice][value=\"a\"]').click()")
        answer(browser, 4)
        click(browser, "Save answer")
        browser.wait_for("document.querySelector('h2').textContent.startsWith('Step 1')")
        hl = browser.js("[...document.querySelectorAll('.line.hl')].map(l => l.textContent).join('\\n')")
        assert "def _module_file" in hl
        for _ in range(9):  # 3 steps x 3 sentences, by keyboard
            browser.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight'}))")
        browser.wait_for("document.querySelector('h2').textContent.startsWith('Question 1')")
        # q-trace: short answer
        browser.js("document.querySelector('input[type=text]').value = 'shop/models.py'")
        answer(browser, 3)
        click(browser, "Submit")
        assert (
            browser.js("document.querySelector('.ok') && document.querySelector('.ok').textContent")
            == "Correct."
        )
        click(browser, "Continue")
        # q-line: click line 25 of python_ast.py
        browser.js(
            "[...document.querySelectorAll('.line.pick')].find(l => l.dataset.line === '25' && "
            "window.EXPLAIN.views[l.dataset.view].path.endsWith('python_ast.py')).click()"
        )
        answer(browser, 3)
        click(browser, "Submit")
        assert (
            browser.js("document.querySelector('.ok') && document.querySelector('.ok').textContent")
            == "Correct."
        )
        click(browser, "Continue")
        # q-order: submit the shuffled order as-is (partial credit is fine)
        answer(browser, 2)
        click(browser, "Submit")
        click(browser, "Continue")
        # q-mc: right answer, then rate the question
        browser.js("document.querySelector('input[name=choice][value=\"a\"]').click()")
        answer(browser, 4)
        click(browser, "Submit")
        click(browser, "trivia")
        click(browser, "Continue")
        # q-why: flashcard, self-rated
        answer(browser, 3)
        click(browser, "Show answer")
        click(browser, "Good")
        click(browser, "Continue")
        # the pre-question again, now that the lesson is done (learning gain)
        browser.wait_for("document.querySelector('h2').textContent.startsWith('Again')")
        browser.js("document.querySelector('input[name=choice][value=\"a\"]').click()")
        answer(browser, 4)
        click(browser, "Submit")
        click(browser, "Continue")
        browser.wait_for("document.querySelector('h2').textContent === 'Summary'")
        conn = open_learner()
        for _ in range(100):
            if conn.execute("SELECT count(*) FROM answers").fetchone()[0] >= 7:
                break
            time.sleep(0.05)
        rows = conn.execute(
            "SELECT question_id, phase, format, correct, graded_by FROM answers ORDER BY id"
        ).fetchall()
        assert [(r[0], r[1]) for r in rows] == [
            ("p-guess", "pre"),
            ("q-trace", "lesson"),
            ("q-line", "lesson"),
            ("q-order", "lesson"),
            ("q-mc", "lesson"),
            ("q-why", "lesson"),
            ("p-guess", "lesson"),
        ]
        assert rows[1][3] == 1 and rows[2][3] == 1 and rows[5][4] == "self"
        assert conn.execute("SELECT reasons FROM question_ratings").fetchone()[0] == '["trivia"]'
        assert not [m for m in browser.console if "Content Security Policy" in m]
    finally:
        srv.shutdown()


def test_lesson_from_disk_runs_and_offers_resume(lesson_dir: Path, browser: Browser) -> None:
    page = (lesson_dir / "index.html").as_uri()
    browser.open(page)
    assert browser.js("document.getElementById('export').hidden") is False
    click(browser, "Start")
    click(browser, "Skip")
    browser.wait_for("document.querySelector('h2').textContent.startsWith('Step 1')")
    browser.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight'}))")
    assert browser.js("document.querySelectorAll('.line.hl').length") > 0
    browser.call("Page.reload")
    browser.wait_for("!!window.ExplainPlayer && !!document.querySelector('[aria-label=Resume]')")
    assert "Resume at step 1" in browser.js("document.querySelector('[aria-label=Resume]').textContent")
    assert not [m for m in browser.console if "Content Security Policy" in m]


def test_submit_and_reveal_lock_after_first_use(lesson_dir: Path, browser: Browser) -> None:
    browser.open((lesson_dir / "index.html").as_uri())
    browser.js("ExplainPlayer.go('questions', 0)")
    browser.js("document.querySelector('input[type=text]').value = 'wrong'")
    answer(browser, 3)
    click(browser, "Submit")
    assert browser.js(
        "[...document.querySelectorAll('button')].find(b => b.textContent === 'Submit').disabled"
    )
    assert browser.js("document.querySelector('input[type=text]').disabled")
    browser.js("ExplainPlayer.go('questions', 4)")  # flashcard
    answer(browser, 3)
    click(browser, "Show answer")
    assert browser.js(
        "[...document.querySelectorAll('button')].find(b => b.textContent === 'Show answer').disabled"
    )


def test_stale_resume_position_never_blanks_the_page(lesson_dir: Path, browser: Browser) -> None:
    browser.open((lesson_dir / "index.html").as_uri())
    key = browser.js("'explain:pos:' + EXPLAIN.meta.project_id + ':' + EXPLAIN.meta.slug")
    browser.js(f"localStorage.setItem({key!r}, JSON.stringify({{phase: 'step', step: 99, seg: 5, q: 0}}))")
    browser.call("Page.reload")
    browser.wait_for("!!window.ExplainPlayer && !!document.querySelector('h2')")
    browser.js(f"localStorage.setItem({key!r}, JSON.stringify({{phase: 'step', step: 1, seg: 2, q: 0}}))")
    browser.call("Page.reload")
    browser.wait_for("!!window.ExplainPlayer && !!document.querySelector('[aria-label=Resume]')")
    click(browser, "Resume")
    assert browser.js("ExplainPlayer.state.step") == 1 and browser.js("ExplainPlayer.state.seg") == 2
