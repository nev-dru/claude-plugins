from pathlib import Path

from explain_this.adapters.tags import extract

GO = b"""package shop

func (c *Cart) Total() int { return sum(c.Items) }

func sum(items []Item) int {
	return len(items)
}
"""


def test_go_symbols_and_calls() -> None:
    symbols, refs = extract("go", GO)
    by_name = {s.name: s for s in symbols}
    assert by_name["Total"].kind == "method" and by_name["Total"].start_line == 3
    assert by_name["sum"].kind == "function" and (by_name["sum"].start_line, by_name["sum"].end_line) == (
        5,
        7,
    )
    assert by_name["sum"].signature == "func sum(items []Item) int"
    assert ("sum", "call", 3) in {(r.name, r.kind, r.line) for r in refs}


def test_python_symbols() -> None:
    symbols, refs = extract("python", b"class A:\n    def f(self):\n        return g(1)\n")
    assert {(s.name, s.kind) for s in symbols} == {("A", "class"), ("f", "function")}
    assert [(r.name, r.line) for r in refs] == [("g", 3)]


def test_typescript_uses_javascript_base_query() -> None:
    src = b"export function a(x: number): number {\n  return b(x);\n}\nfunction b(y: number) { return y; }\n"
    symbols, refs = extract("typescript", src)
    assert {s.name for s in symbols if s.kind == "function"} == {"a", "b"}
    assert ("b", "call", 2) in {(r.name, r.kind, r.line) for r in refs}


def test_query_cursor_outlives_its_captures() -> None:
    """Regression: freeing the QueryCursor while reading match nodes segfaulted (use-after-free)."""
    import subprocess
    import sys
    from pathlib import Path

    sample = Path(__file__).parent / "fixtures" / "cursor_lifetime_crash.py.txt"
    code = (
        "from explain_this.adapters.tags import extract; import sys;"
        f"s, r = extract('python', open({str(sample)!r}, 'rb').read()); sys.exit(0 if s and r else 3)"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, check=False)
    assert proc.returncode == 0, f"extract crashed or found nothing (exit {proc.returncode})"


def test_adapting_this_repo_does_not_corrupt_memory(tmp_path: Path) -> None:
    """Regression: with py-tree-sitter 0.26.0, adapting this repo (Python, Go and TypeScript files in one
    process) corrupted the heap and segfaulted far away, e.g. in ast.parse. Pinned to <0.26."""
    import os
    import subprocess
    import sys

    root = Path(__file__).resolve().parent.parent
    env = {**os.environ, "EXPLAIN_THIS_HOME": str(tmp_path / "home")}
    proc = subprocess.run(
        [sys.executable, "-X", "faulthandler", str(root / "explain.py"), "adapt", "--repo", str(root)],
        capture_output=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode()[-800:]
