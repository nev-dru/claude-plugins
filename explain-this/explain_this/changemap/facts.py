"""What code alone can say about one area: who uses what it edits, what it adds or removes that someone
outside could notice, where its definitions start and which tests to run. Each sentence is made here
from the blast radius and the index's links; none comes from the model."""

import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass

from explain_this.adapters.links import is_possible
from explain_this.adapters.roles import file_role, is_test_file
from explain_this.blast.model import (
    BlastRadius,
    Dependency,
    EnvVar,
    Flag,
    OutsideFile,
    Setting,
    Signature,
    SymbolRef,
)
from explain_this.changemap.model import EditPoint, Place, Sentence

_PLACES = 6  # places listed under one sentence
_NAMES = 4  # names written out in one sentence
_TESTS = 5  # test files named under To edit by hand
_EDIT_POINTS = 3
_VERBS = {"added": "Adds", "removed": "Removes", "changed": "Changes"}


@dataclass(frozen=True)
class Links:
    """Who uses what, read once for every area: `users[p]` are the files with a certain use of something
    defined in p; `tests[p]` counts each test file's uses of it; `uses[k]` counts the certain uses of
    the definition with key k from other files."""

    users: dict[str, set[str]]
    tests: dict[str, Counter[str]]
    uses: Counter[str]


@dataclass(frozen=True)
class Facts:
    blast: list[Sentence]
    surface: list[Sentence]
    edit: list[EditPoint]
    tests: list[Place]
    more_tests: int

    def lines(self) -> list[str]:
        """Each fact with its files and lines written out, as the model is shown them."""
        return [_with_places(s) for s in [*self.blast, *self.surface]]


def read_links(conn: sqlite3.Connection) -> Links:
    rows = conn.execute(
        "SELECT s.path, d.path, d.key, e.kind, e.method FROM edges e JOIN nodes s ON s.id = e.src "
        "JOIN nodes d ON d.id = e.dst "
        "WHERE e.kind IN ('calls', 'references', 'inherits', 'imports', 'tests') "
        "AND e.status IN ('auto', 'accepted') AND s.kind != 'hunk' AND s.path IS NOT NULL "
        "AND d.path IS NOT NULL"
    ).fetchall()
    users: dict[str, set[str]] = defaultdict(set)
    tests: dict[str, Counter[str]] = defaultdict(Counter)
    uses: Counter[str] = Counter()
    for src, dst, key, kind, method in rows:
        if is_possible(str(method)):
            continue
        if src == dst:
            continue
        if kind != "tests":
            uses[str(key)] += 1
        if kind == "tests":
            tests[str(dst)][str(src)] += 1
        else:
            users[str(dst)].add(str(src))
    return Links(users, tests, uses)


def _with_places(s: Sentence) -> str:
    where = [p.path if p.line is None else f"{p.path}:{p.line}" for p in s.places]
    return f"{s.text} ({', '.join(where)})" if where else s.text


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _listed(names: list[str]) -> str:
    shown = [f"`{n}`" for n in names[:_NAMES]]
    more = len(names) - len(shown)
    if more:
        return ", ".join(shown) + f" and {more} more"
    return shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]


def _counted(text: str, places: list[Place]) -> Sentence:
    """`text` counts every place; the page links only the first few and says so."""
    some = f" The first {_PLACES} are listed." if len(places) > _PLACES else ""
    return Sentence(text=text + some, places=places[:_PLACES])


def _at(ref: SymbolRef) -> Place:
    return Place(path=ref.path, line=ref.line)


def _site(site: str) -> Place:
    path, _, line = site.rpartition(":")
    return Place(path=path, line=int(line)) if path and line.isdigit() else Place(path=site)


def _mine(files: list[OutsideFile], paths: set[str]) -> list[Place]:
    """The files that use something this area defines, each at its first such line."""
    out: list[Place] = []
    for f in files:
        lines = [n for use in f.uses if use.target.path in paths for n in use.lines]
        if any(use.target.path in paths for use in f.uses):
            out.append(Place(path=f.path, line=min(lines) if lines else None))
    return out


# -- blast radius -------------------------------------------------------------------------------------
def _outside(blast: BlastRadius, paths: set[str]) -> list[Sentence]:
    product = _mine(blast.outside_certain.product, paths)
    tests = _mine(blast.outside_certain.tests, paths)
    maybe = _mine([*blast.outside_possible.product, *blast.outside_possible.tests], paths)
    out: list[Sentence] = []
    if product:
        verb = "uses" if len(product) == 1 else "use"
        out.append(_counted(f"{_count(len(product), 'unchanged file')} {verb} what it edits.", product))
    if tests:
        verb = "uses" if len(tests) == 1 else "use"
        too = " too" if product else ""
        out.append(_counted(f"{_count(len(tests), 'unchanged test file')} {verb} it{too}.", tests))
    if maybe:
        text = f"{_count(len(maybe), 'more file')} may use it: only a name matches, so check by hand."
        out.append(_counted(text, maybe))
    return out


def _other_areas(links: Links, paths: set[str], area_of: dict[str, str]) -> list[Sentence]:
    """`area_of` maps each changed file outside this area to its area's title."""
    using = sorted({area_of[u] for p in paths for u in links.users.get(p, ()) if u in area_of})
    if not using:
        return []
    verb = "uses" if len(using) == 1 else "use"
    return [
        Sentence(
            text=f"Inside this change, {_count(len(using), 'other area')} {verb} it: {'; '.join(using)}."
        )
    ]


def _stale(found: list[Signature]) -> list[Place]:
    """Certain callers on lines the change left alone, each at its first such line. One that needs no edit
    (a new parameter with a default) is listed too: the index compares lines, not what a call accepts."""
    callers = [c for s in found for c in s.certain if c.state != "updated"]
    return [Place(path=c.path, line=min(c.unchanged_lines, default=None)) for c in callers]


def _signatures(blast: BlastRadius, paths: set[str]) -> list[Sentence]:
    found = [s for s in blast.signatures if s.symbol.path in paths]
    if not found:
        return []
    verb = "is" if len(found) == 1 else "are"
    text = f"Changes how {_listed([s.symbol.name for s in found])} {verb} called."
    out = [Sentence(text=text, places=[_at(s.symbol) for s in found[:_PLACES]])]
    if stale := _stale(found):
        fits = "check that it still fits" if len(stale) == 1 else "check that each still fits"
        text = f"{_count(len(stale), 'caller')} on lines this change left alone: {fits}."
        out.append(_counted(text, stale))
    return out


def _removed(blast: BlastRadius, paths: set[str]) -> list[Sentence]:
    found = [r for r in blast.removed if r.path in paths]
    if not found:
        return []
    still = [site for r in found for site in r.still_named]
    text = f"Removes {_listed([r.name for r in found])}."
    if still:
        text += f" {_count(len(still), 'place')} still use{'s' * (len(still) == 1)} the name."
    return [Sentence(text=text, places=[_site(s) for s in still[:_PLACES]])]


def _untested(blast: BlastRadius, paths: set[str]) -> list[Sentence]:
    found = [s for s in blast.untested.not_reached if s.path in paths]
    if not found:
        return []
    text = f"No test the index can follow reaches {_listed([s.name for s in found])}."
    return [Sentence(text=text, places=[_at(s) for s in found[:_PLACES]])]


def _blast(blast: BlastRadius, links: Links, paths: set[str], area_of: dict[str, str]) -> list[Sentence]:
    users = [*_outside(blast, paths), *_other_areas(links, paths, area_of)]
    if not users:
        users = [Sentence(text="Nothing outside this area uses what it edits, as far as the index can see.")]
    return [*users, *_signatures(blast, paths), *_removed(blast, paths), *_untested(blast, paths)]


# -- what merging changes besides behaviour: commands, settings, dependencies -------------------------
_FLAG_KINDS = (
    ("command", "added", "Adds"),
    ("command", "removed", "Removes"),
    ("flag", "added", "Adds"),
    ("flag", "removed", "Removes"),
)


def _named(found: list[Flag], kind: str, verb: str) -> Sentence:
    names = list(dict.fromkeys(f.name for f in found))  # a flag several commands take counts once
    places = [Place(path=p) for p in dict.fromkeys(f.file for f in found)]
    return Sentence(text=f"{verb} {_count(len(names), kind)}: {_listed(names)}.", places=places)


def _flags(blast: BlastRadius, paths: set[str]) -> list[Sentence]:
    mine = [f for f in blast.flags if f.file in paths]
    out: list[Sentence] = []
    for kind, change, verb in _FLAG_KINDS:
        if found := [f for f in mine if f.kind == kind and f.change == change]:
            out.append(_named(found, kind, verb))
    return out


def _read_here(blast: BlastRadius, paths: set[str]) -> list[tuple[EnvVar, list[Place]]]:
    """Each environment variable this area's files read, with the places they read it."""
    here = [(e, [place for s in e.sites if (place := _site(s)).path in paths]) for e in blast.environment]
    return [(e, places) for e, places in here if places]


def _environment(blast: BlastRadius, paths: set[str]) -> list[Sentence]:
    here = _read_here(blast, paths)
    out: list[Sentence] = []
    for change, verb in (("added", "Reads"), ("removed", "No longer reads")):
        found = [(e, places) for e, places in here if e.change == change]
        if found:
            places = [place for _, places in found for place in places]
            text = (
                f"{verb} {_count(len(found), 'environment variable')}: {_listed([e.name for e, _ in found])}."
            )
            out.append(Sentence(text=text, places=places[:_PLACES]))
    return out


def _settings_file(path: str, mine: list[Setting]) -> Sentence:
    changes = {s.change for s in mine}
    verb = _VERBS[mine[0].change] if len(changes) == 1 else "Changes"
    keys = [s.key for s in mine if s.key]  # empty for a format the index does not parse
    what = f"{_count(len(keys), 'setting')}: {_listed(keys)}" if keys else "a settings file"
    return Sentence(text=f"{verb} {what}.", places=[Place(path=path)])


def _settings(blast: BlastRadius, paths: set[str]) -> list[Sentence]:
    files = sorted({s.file for s in blast.settings if s.file in paths})
    return [_settings_file(path, [s for s in blast.settings if s.file == path]) for path in files]


def _manifest(path: str, mine: list[Dependency]) -> Sentence:
    counts = Counter(d.change for d in mine)
    parts = [f"{verb.lower()} {counts[change]}" for change, verb in _VERBS.items() if counts[change]]
    text = f"{', '.join(parts).capitalize()} {'dependency' if len(mine) == 1 else 'dependencies'}"
    return Sentence(text=f"{text}: {_listed([d.name for d in mine])}.", places=[Place(path=path)])


def _dependencies(blast: BlastRadius, paths: set[str]) -> list[Sentence]:
    manifests = sorted({d.file for d in blast.dependencies if d.file in paths})
    out = [_manifest(path, [d for d in blast.dependencies if d.file == path]) for path in manifests]
    for path in sorted(p for p in blast.lock_files if p in paths):
        out.append(Sentence(text="Updates a lock file.", places=[Place(path=path)]))
    return out


def _migrations(blast: BlastRadius, paths: set[str]) -> list[Sentence]:
    found = [m for m in blast.migrations if m.path in paths]
    if not found:
        return []
    places = [Place(path=m.path) for m in found[:_PLACES]]
    return [Sentence(text=f"Touches {_count(len(found), 'database migration')}.", places=places)]


# -- where to edit, and what to run after -------------------------------------------------------------
def _edit_points(blast: BlastRadius, links: Links, paths: set[str]) -> list[EditPoint]:
    """The changed definitions other files use most: where an edit by hand most likely starts. Shown
    when the model names no place of its own; none is offered when no other file uses the area."""
    mine = [r.symbol for r in blast.changed if r.symbol.path in paths and file_role(r.symbol.path) == "code"]
    used = [s for s in mine if links.uses[s.key]]
    ranked = sorted(used, key=lambda s: (-links.uses[s.key], s.path, s.line))
    return [EditPoint(label=f"`{s.name}` ({s.kind})", place=_at(s)) for s in ranked[:_EDIT_POINTS]]


def _tests(links: Links, rows: list[tuple[str, str]], paths: set[str]) -> list[str]:
    """This area's own changed test files, then the test files that use its code most."""
    own = [path for path, _ in rows if is_test_file(path)]
    used: Counter[str] = Counter()
    for p in paths:
        used.update(links.tests.get(p, Counter()))
    others = [t for t, _ in sorted(used.items(), key=lambda kv: (-kv[1], kv[0])) if t not in own]
    return [*own, *others]


def area_facts(
    blast: BlastRadius, links: Links, rows: list[tuple[str, str]], area_of: dict[str, str]
) -> Facts:
    """`rows` are this area's (path, role) pairs; `area_of` names the area of every other changed file."""
    paths = {path for path, _ in rows}
    tests = _tests(links, rows, paths)
    surface = [
        *_flags(blast, paths),
        *_environment(blast, paths),
        *_settings(blast, paths),
        *_dependencies(blast, paths),
        *_migrations(blast, paths),
    ]
    return Facts(
        blast=_blast(blast, links, paths, area_of),
        surface=surface,
        edit=_edit_points(blast, links, paths),
        tests=[Place(path=t) for t in tests[:_TESTS]],
        more_tests=max(0, len(tests) - _TESTS),
    )
