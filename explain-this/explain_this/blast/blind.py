"""What the analysis cannot see, said with the places in this change where it matters."""

import json
import re

from explain_this.adapters.links import family
from explain_this.adapters.roles import file_role
from explain_this.blast.files import Sides
from explain_this.blast.index import View
from explain_this.blast.model import Blind, SymbolRef
from explain_this.blast.signals import run_time_lookups

_FOLLOWED = {"python", "javascript", "go"}  # language families whose imports the links follow
# Lines that change nothing a caller could notice: blank, comments, imports, docstring quotes.
_QUIET = re.compile(r"""^\s*($|#|//|/\*|\*|import\b|from\b|package\b|use\b|\"\"\"|''')""")


def _file_facts(view: View) -> dict[str, tuple[str | None, int]]:
    """(language, tier) of each changed file the index holds."""
    rows = view.conn.execute("SELECT path, attrs FROM nodes WHERE kind = 'file'")
    out: dict[str, tuple[str | None, int]] = {}
    for path, attrs in rows:
        if path in view.touched.paths:
            facts = json.loads(attrs or "{}")
            out[str(path)] = (facts.get("language"), int(facts.get("tier", 3)))
    return out


def _outside_definitions(view: View, f: Sides) -> int:
    """Changed lines of a file that sit in no function, class or constant and are not quiet."""
    nodes = view.catalog.by_path.get(f.path, [])
    lines = f.lines(new=True)
    return sum(
        1
        for n in view.touched.new.get(f.path, frozenset())
        if 0 < n <= len(lines) and not _QUIET.match(lines[n - 1]) and not any(node.holds(n) for node in nodes)
    )


def _text_only(paths: list[str]) -> list[Blind]:
    if not paths:
        return []
    why = "These changed files are read as text, with no grammar, so nothing links to or from them."
    return [Blind(what="Code read as text only", why=why, examples=paths)]


def _unfollowed(paths: list[str]) -> list[Blind]:
    if not paths:
        return []
    why = (
        "Imports are followed for Python, JavaScript, TypeScript and Go. In these changed files a name "
        "from another file is joined by name only, so its users are listed as possible."
    )
    return [Blind(what="Languages whose imports are not followed", why=why, examples=paths)]


def _top_level(view: View, files: list[Sides], parsed: set[str]) -> list[Blind]:
    found = [(f.path, _outside_definitions(view, f)) for f in files if f.path in parsed]
    loose = [f"{path} ({n} line{'' if n == 1 else 's'})" for path, n in found if n]
    if not loose:
        return []
    why = (
        "These changed lines sit outside every function, class and constant. Each file that imports "
        "the module runs them, and those files are not listed."
    )
    return [Blind(what="Changed lines at the top level of a file", why=why, examples=loose)]


def _structure(view: View, files: list[Sides]) -> list[Blind]:
    facts = _file_facts(view)
    code = {p for p in facts if file_role(p) in ("code", "test")}
    text_only = sorted(p for p in code if facts[p][1] == 3)
    unfollowed = sorted(p for p in code if facts[p][1] != 3 and family(facts[p][0]) not in _FOLLOWED)
    return [*_text_only(text_only), *_unfollowed(unfollowed), *_top_level(view, files, code - set(text_only))]


# Decorators that hand the function straight back: nothing else gets to keep and call it.
_PLAIN = re.compile(
    r"@(?:\w+\.)*(classmethod|staticmethod|property|abstractmethod|override|overload|wraps|cache|lru_cache"
    r"|cached_property|contextmanager|dataclass)\b"
)


def _decorators(lines: list[str], line: int) -> list[str]:
    """The decorator lines directly above a definition that starts on `line`, nearest first."""
    found: list[str] = []
    at = line - 2
    while 0 <= at < len(lines) and lines[at].strip().startswith("@"):
        found.append(lines[at].strip())
        at -= 1
    return [d for d in found if not _PLAIN.match(d)]


def _decorated(files: list[Sides], unreached: list[SymbolRef]) -> list[Blind]:
    """Changed definitions no test reaches that sit under a decorator, which may call them out of sight."""
    text = {f.path: f.lines(new=True) for f in files}
    found = [
        f"{ref.path}:{ref.line} {ref.name} ({', '.join(above)})"
        for ref in unreached
        if (above := _decorators(text.get(ref.path, []), ref.line))
    ]
    if not found:
        return []
    why = (
        "A decorator is handed the function and may keep it to call later, as a registry of rules, routes "
        "or handlers does. No link shows that call, so these changed functions, and code only they call, "
        "are listed as reached by no test even when a test runs them."
    )
    return [Blind(what="Functions handed to a decorator", why=why, examples=found)]


def notes(
    view: View,
    files: list[Sides],
    skipped: list[tuple[str, str]],
    unparsed: list[str],
    unreached: list[SymbolRef],
) -> list[Blind]:
    lookups = run_time_lookups(files)
    out = [
        Blind(
            what="Names chosen while the program runs",
            why=(
                "A name looked up at run time (getattr, a registry, a handler picked by a string) leaves no "
                "link, so what it reaches is missing." + (" These changed lines do it." if lookups else "")
            ),
            examples=lookups,
        ),
        Blind(
            what="Other repositories and services",
            why=(
                "Only this repository is indexed. Code elsewhere that imports it, runs its commands or "
                "reads its files is not listed."
            ),
        ),
        Blind(
            what="Tests that run code without calling it",
            why=(
                "A test that starts a command, sends a request or loads a file reaches code through no "
                "link, so code listed as reached by no test may still be tested."
            ),
        ),
        Blind(
            what="Whether an updated caller is right",
            why=(
                "A caller of a changed signature counts as updated when the lines of its call are part of "
                "the change. Whether it now passes the right arguments is not checked."
            ),
        ),
    ]
    out += _decorated(files, unreached)
    out += _structure(view, files)
    if skipped:
        why = "These changed files were not read: they look like credentials, are binary or are too large."
        out.append(Blind(what="Files not read", why=why, examples=[f"{p} ({r})" for p, r in skipped]))
    if unparsed:
        why = "These changed files could not be parsed, so their dependencies and settings are not compared."
        out.append(Blind(what="Manifests and settings not parsed", why=why, examples=unparsed))
    return out
