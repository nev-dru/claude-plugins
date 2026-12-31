from pathlib import Path

from explain_this.models import Lesson
from explain_this.render import anchor_key, build_views, highlight, quote_lines
from tests.lesson_factory import make_store_and_lesson


def test_quote_lines_maps_within_unit() -> None:
    body = "def f():\n    a = 1\n    return a\n"
    assert quote_lines(body, 10, "a = 1") == (11, 11)
    assert quote_lines(body, 10, "a = 1\n    return a") == (11, 12)
    assert quote_lines(body, 10, "missing") == (10, 12)


def test_highlight_one_escaped_line_per_source_line() -> None:
    lines = highlight("x.py", 'x = "<b>"\n# note\ndef f():\n    pass\n')
    assert len(lines) == 4
    assert "&lt;b&gt;" in lines[0] and "<b>" not in lines[0]
    assert 'class="t-c"' in lines[1] and 'class="t-k"' in lines[2]


def test_highlight_multiline_string_keeps_line_count() -> None:
    assert len(highlight("x.py", 'S = """a\nb\nc"""\n')) == 3


def test_highlight_unknown_extension_is_plain_text() -> None:
    assert highlight("notes.unknownext", "a < b\n") == ["a &lt; b"]


def test_build_views_anchors_every_citation(tmp_path: Path) -> None:
    repo, conn, data, _ = make_store_and_lesson(tmp_path)
    lesson = Lesson.model_validate(data)
    views, anchors = build_views(conn, repo, lesson)
    for _, c in lesson.all_citations():
        a = anchors[anchor_key(c.unit_id, c.quote)]
        view = views[a.view]
        assert view.first_line <= a.start <= a.end < view.first_line + len(view.lines)
    pricing = next(v for v in views.values() if v.path == "shop/pricing.py")
    assert pricing.first_line == 1 and any("apply_discount" in ln for ln in pricing.lines)


def test_build_views_windows_long_files(tmp_path: Path) -> None:
    repo, conn, data, _ = make_store_and_lesson(tmp_path)
    views, _ = build_views(conn, repo, Lesson.model_validate(data), max_lines=5, margin=1)
    assert all(len(v.lines) <= 20 for v in views.values())
    assert any(v.first_line > 1 for v in views.values())


def test_build_views_renders_files_deleted_from_the_worktree(tmp_path: Path) -> None:
    repo, conn, data, _ = make_store_and_lesson(tmp_path)
    (repo / "shop" / "pricing.py").unlink()
    views, _ = build_views(conn, repo, Lesson.model_validate(data))
    assert any(v.path == "shop/pricing.py" and v.lines for v in views.values())
