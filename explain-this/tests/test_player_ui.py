"""Layout and interaction faults found while walking through the sample lesson."""

import re
from pathlib import Path

import pytest

from tests.cdp import CHROME, Browser, answer, click
from tests.sample import REPO, build_sample, sample_lesson

pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome not installed")

STEP2_LAST = (
    "ExplainPlayer.go('step', 1); for (let i = 0; i < 2; i++) "
    "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight'})); true"
)


def open_lesson(b: Browser, folder: Path, width: int = 1200, height: int = 900) -> None:
    b.open((folder / "index.html").as_uri())
    b.viewport(width, height)


def test_highlight_scrolls_the_code_pane_not_the_page(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    browser.js(STEP2_LAST)  # highlights line 65, far down the file
    browser.js("new Promise(r => setTimeout(r, 600))")
    assert browser.js("window.scrollY") == 0
    assert browser.js("document.getElementById('codepane').scrollTop") > 0
    assert browser.js("document.querySelector('h1').getBoundingClientRect().top") >= 0


def test_code_pane_gets_most_of_the_width(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    assert browser.js("document.getElementById('codepane').getBoundingClientRect().width") >= 520


def test_messages_appear_next_to_the_action(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    browser.js("ExplainPlayer.go('questions', 0)")
    click(browser, "Submit")  # no answer, no confidence
    msg = "document.querySelector('#lessonpane .msg')"
    assert browser.js(f"{msg} && {msg}.textContent") == "Answer first."
    assert browser.js(f"{msg}.getBoundingClientRect().bottom <= innerHeight")


def test_rating_chip_shows_the_choice(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    browser.js("ExplainPlayer.go('questions', 3)")
    browser.js("document.querySelector('input[name=choice][value=\"a\"]').click()")
    answer(browser, 3)
    click(browser, "Submit")
    click(browser, "trivia")
    assert (
        browser.js(
            "[...document.querySelectorAll('button')].find(b => b.textContent === 'trivia')"
            ".getAttribute('aria-pressed')"
        )
        == "true"
    )


def test_disabled_buttons_look_disabled(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    browser.js("ExplainPlayer.go('questions', 0)")
    browser.js("document.querySelector('input[type=text]').value = 'x'")
    answer(browser, 3)
    click(browser, "Submit")
    btn = "[...document.querySelectorAll('button')].find(b => b.textContent === 'Submit')"
    assert float(browser.js(f"getComputedStyle({btn}).opacity")) < 1


def test_order_moves_keep_keyboard_focus(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    browser.js("ExplainPlayer.go('questions', 2)")
    browser.js(
        "document.querySelectorAll('.order li')[3].querySelector('button[aria-label=\"Move up\"]').click()"
    )
    assert browser.js(
        "document.activeElement === "
        "document.querySelectorAll('.order li')[2].querySelector('button[aria-label=\"Move up\"]')"
    )


def test_theme_select_is_readable_in_dark_mode(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    browser.color_scheme("dark")
    assert (
        browser.js("getComputedStyle(document.getElementById('theme')).backgroundColor")
        != "rgb(255, 255, 255)"
    )


def test_backticks_render_as_inline_code(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    browser.js("ExplainPlayer.go('pre', 0)")
    prompt = "document.querySelector('#lessonpane h2 + p')"
    assert (
        browser.js(f"{prompt}.querySelector('code') && {prompt}.querySelector('code').textContent")
        == "class Special(Base)"
    )
    assert "`" not in browser.js(f"{prompt}.textContent")


def test_flashcard_self_rating_shows_the_choice(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    browser.js("ExplainPlayer.go('questions', 4)")
    answer(browser, 3)
    click(browser, "Show answer")
    click(browser, "Good")
    assert (
        browser.js(
            "[...document.querySelectorAll('button')].find(b => b.textContent === 'Good')"
            ".getAttribute('aria-pressed')"
        )
        == "true"
    )


def test_programmatic_focus_target_has_no_ring(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    browser.js("ExplainPlayer.go('step', 0)")  # moves focus to <main>
    assert browser.js("document.activeElement.id") == "main"
    assert browser.js("getComputedStyle(document.getElementById('main')).outlineStyle") == "none"


# --- /code-review high findings -------------------------------------------------------------


def test_saved_question_position_from_a_longer_build_never_blanks(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    key = browser.js("'explain:pos:' + EXPLAIN.meta.project_id + ':' + EXPLAIN.meta.slug")
    browser.js(
        f"localStorage.setItem({key!r}, JSON.stringify({{phase: 'questions', step: 9, seg: 0, q: 0}}))"
    )
    browser.call("Page.reload")
    browser.wait_for("!!window.ExplainPlayer && !!document.querySelector('h2')")
    assert "Resume" in browser.js("document.body.textContent")


def test_skipping_a_click_lines_pre_question_leaves_no_pickable_lines(
    lesson_dir: Path, browser: Browser
) -> None:
    open_lesson(browser, lesson_dir)
    browser.js("EXPLAIN.lesson.pre_questions = [EXPLAIN.lesson.questions[1]]; ExplainPlayer.go('pre', 0)")
    assert browser.js("document.querySelectorAll('.line.pick').length") > 0
    click(browser, "Skip")
    assert browser.js("document.querySelectorAll('.line.pick, .line[tabindex]').length") == 0


def test_back_across_a_step_saves_the_sentence_shown(lesson_dir: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    browser.js("ExplainPlayer.go('step', 1)")
    browser.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowLeft'}))")
    key = browser.js("'explain:pos:' + EXPLAIN.meta.project_id + ':' + EXPLAIN.meta.slug")
    pos = browser.js(f"JSON.parse(localStorage.getItem({key!r}))")
    assert (pos["step"], pos["seg"]) == (0, 2)
    seg0 = (
        "ExplainPlayer.log.pending()"
        ".filter(e => e.kind === 'segment' && e.step_id === 's1' && e.payload.index === 0)"
    )
    assert browser.js(f"{seg0}.length") == 0


def test_pre_questions_are_asked_again_after_the_questions(lesson_dir: Path, browser: Browser) -> None:
    """Same ids, phase lesson: the before/after gain becomes measurable."""
    open_lesson(browser, lesson_dir)
    n = browser.js("EXPLAIN.lesson.questions.length")
    pre = browser.js("EXPLAIN.lesson.pre_questions.length")
    assert browser.js("ExplainPlayer.questionList('questions').length") == n + pre
    assert f"then {n + pre} questions" in browser.js("document.body.textContent")
    browser.js(f"ExplainPlayer.go('questions', {n})")
    assert browser.js("document.querySelector('h2').textContent").startswith("Again")


def test_the_intro_says_where_the_code_is(lesson_dir: Path, tmp_path: Path, browser: Browser) -> None:
    open_lesson(browser, lesson_dir)
    where = browser.js("document.querySelector('#lessonpane .where').textContent")
    repo = (tmp_path / REPO).resolve()
    assert where.startswith(f"In {REPO} (") and str(repo) in where
    assert browser.js("document.querySelector('.view h3').title").startswith(f"{repo}/")


def glossary_lesson(tmp_path: Path, where: str = "step") -> Path:
    """The sample lesson with a one-entry glossary on a word from its first sentence (or its first claim, or
    its first multiple-choice question's prompt)."""
    data = sample_lesson()
    first = data["steps"][0]
    texts = {
        "step": first["segments"][0]["text"],
        "claim": first["claims"][0]["text"],
        "question": data["questions"][3]["prompt"],
    }
    plain = re.sub(r"`[^`]+`", "", texts[where])
    word = next(w for w in re.findall(r"[A-Za-z]{6,}", plain))
    data["glossary"] = [{"term": word, "definition": "A test definition.", "source": "general"}]
    return build_sample(tmp_path, data, "python-ast-glossary")


def test_a_term_opens_its_definition_and_escape_closes_it(tmp_path: Path, browser: Browser) -> None:
    open_lesson(browser, glossary_lesson(tmp_path))
    browser.js("ExplainPlayer.go('step', 0)")
    browser.js("document.querySelector('#lessonpane button.term').click()")
    box = "document.querySelector('.termbox')"
    assert "A test definition." in browser.js(f"{box}.textContent")
    assert "General definition" in browser.js(f"{box}.textContent")
    browser.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
    assert browser.js(f"{box} === null")
    assert browser.js("document.activeElement.classList.contains('term')")


def test_a_definition_in_a_list_stays_inside_the_item_that_uses_the_term(
    tmp_path: Path, browser: Browser
) -> None:
    """A reported flaw: "a definition box is placed inside a list element", where a screen reader counts it as
    one of the list's items."""
    open_lesson(browser, glossary_lesson(tmp_path, "claim"))
    last = browser.js("EXPLAIN.lesson.steps[0].segments.length - 1")
    browser.js(f"ExplainPlayer.go('step', 0, {last})")
    browser.js("document.querySelector('.claims button.term').click()")
    assert browser.js("[...document.querySelector('.claims').children].map(n => n.tagName)") == ["LI"]
    assert "A test definition." in browser.js("document.querySelector('.claims li').textContent")


def test_the_glossary_panel_lists_every_term(tmp_path: Path, browser: Browser) -> None:
    open_lesson(browser, glossary_lesson(tmp_path))
    browser.js("ExplainPlayer.go('step', 0)")
    browser.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'g'}))")
    assert "A test definition." in browser.js("document.querySelector('#lessonpane .glossary').textContent")


def test_questions_show_no_definitions_before_the_answer(tmp_path: Path, browser: Browser) -> None:
    """Final review 4: a definition (or "show the code") in a question would give the answer away."""
    open_lesson(browser, glossary_lesson(tmp_path, "question"))
    browser.js("ExplainPlayer.go('questions', 3)")
    assert "Two unrelated files" in browser.js("document.querySelector('#lessonpane').textContent")
    assert browser.js("document.querySelectorAll('#lessonpane button.term').length") == 0


def test_the_glossary_and_transcript_keys_do_nothing_outside_a_step(tmp_path: Path, browser: Browser) -> None:
    """A reported flaw: "g and t keys change hidden state outside a step", so the next step opened with a
    panel nobody had asked for there."""
    open_lesson(browser, glossary_lesson(tmp_path))
    shown = "document.querySelectorAll('#lessonpane .transcript, #lessonpane .glossary').length"
    press_both = (
        "for (const key of ['g', 't']) document.dispatchEvent(new KeyboardEvent('keydown', {key})); true"
    )
    for elsewhere in ("intro", "questions"):
        browser.js(f"ExplainPlayer.go({elsewhere!r}, 0)")
        browser.js(press_both)
        browser.js("ExplainPlayer.go('step', 0)")
        assert browser.js(shown) == 0
    browser.js(press_both)
    assert browser.js(shown) == 2
