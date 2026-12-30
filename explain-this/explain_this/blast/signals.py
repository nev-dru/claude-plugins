"""What a change does to the ways a program is driven from outside: the environment variables it reads, its
commands and flags, its migrations. Also the places it looks names up while running, which no link can show.
Read from both sides of each changed file, not from the index."""

import ast
import re
from collections import defaultdict
from collections.abc import Iterator
from pathlib import PurePosixPath
from typing import Literal

from explain_this.adapters.roles import file_role
from explain_this.blast.files import Sides
from explain_this.blast.model import Change, EnvVar, Flag, Migration

_NAME = r"([A-Za-z_][A-Za-z0-9_]*)"
_ENV_READS = [
    re.compile(rf"""environ(?:\.get|\.setdefault|\.pop)?\s*[\[(]\s*["']{_NAME}["']"""),  # Python
    re.compile(rf"""getenv\(\s*["']{_NAME}["']"""),  # Python, C, PHP, Java's System.getenv
    re.compile(rf"""process\.env\.{_NAME}"""),  # JavaScript
    re.compile(rf"""process\.env\[\s*["']{_NAME}["']"""),
    re.compile(rf"""import\.meta\.env\.{_NAME}"""),
    re.compile(rf"""os\.(?:Getenv|LookupEnv)\(\s*"{_NAME}"\s*\)"""),  # Go
    re.compile(rf"""env::var(?:_os)?\(\s*"{_NAME}"\s*\)"""),  # Rust
    re.compile(rf"""ENV(?:\.fetch\(|\[)\s*["']{_NAME}["']"""),  # Ruby
]
_MIGRATION = re.compile(r"(^|/)(migrations?|alembic/versions|db/migrate)/[^/]+$")
_OPTION = re.compile(r"""\.(?:option|requiredOption)\(\s*["'`]([^"'`]+)["'`]""")  # commander, yargs
_COMMAND = re.compile(r"""\.command\(\s*["'`]([\w:\-]+)""")
_GO_FLAG = re.compile(r"""(?:flag|Flags\(\)|PersistentFlags\(\))\.\w+\(\s*(?:&[\w.]+\s*,\s*)?"([\w\-]+)\"""")
_LONG = re.compile(r"--[\w\-]+")
_RUN_TIME = [
    re.compile(r"\b(?:getattr|__import__|eval|exec)\("),
    re.compile(r"\bimportlib\.import_module\("),
    re.compile(r"\b(?:globals|locals)\(\)\["),
    re.compile(r"\bnew Function\("),
    re.compile(r"\b(?:require|import)\(\s*[^\"'`)\s]"),  # a module chosen by a variable
    re.compile(r"\breflect\.\w+\("),
]
Kind = Literal["command", "flag"]
Found = tuple[str | None, Kind, str]  # (command, kind, name)
_SIDES: tuple[Literal["added", "removed"], ...] = ("added", "removed")


def _is_product(path: str) -> bool:
    return file_role(path) == "code"


# -- environment variables ----------------------------------------------------------------------------
def _env_reads(text: str | None) -> dict[str, list[int]]:
    out: dict[str, list[int]] = defaultdict(list)
    for number, line in enumerate((text or "").split("\n"), 1):
        for pattern in _ENV_READS:
            for m in pattern.finditer(line):
                if number not in out[m[1]]:
                    out[m[1]].append(number)
    return out


def environment(files: list[Sides]) -> list[EnvVar]:
    """Variables the changed product files read after the change and did not before, and the reverse. A
    variable only moved from one changed file to another is neither."""
    old: dict[str, list[str]] = defaultdict(list)
    new: dict[str, list[str]] = defaultdict(list)
    for f in files:
        if not _is_product(f.path):
            continue
        for sites, text in ((old, f.old), (new, f.new)):
            for name, lines in _env_reads(text).items():
                sites[name] += [f"{f.path}:{n}" for n in lines]
    added = [EnvVar(name=n, change="added", sites=new[n]) for n in sorted(new) if n not in old]
    removed = [EnvVar(name=n, change="removed", sites=old[n]) for n in sorted(old) if n not in new]
    return added + removed


# -- migrations ---------------------------------------------------------------------------------------
def migrations(files: list[Sides]) -> list[Migration]:
    out: list[Migration] = []
    for f in files:
        if _MIGRATION.search(f.path) and PurePosixPath(f.path).name != "__init__.py":
            change: Change = "added" if f.old is None else "removed" if f.new is None else "changed"
            out.append(Migration(path=f.path, change=change))
    return out


# -- commands and flags -------------------------------------------------------------------------------
def _strings(call: ast.Call) -> list[str]:
    return [a.value for a in call.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]


def _flag_name(names: list[str]) -> str | None:
    dashed = [n for n in names if n.startswith("-")]
    return next((n for n in dashed if n.startswith("--")), dashed[0] if dashed else None)


def _parser_calls(tree: ast.Module) -> Iterator[tuple[ast.Call, str | None]]:
    """Each method call in source order, with the variable its result is assigned to."""
    assigned: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            assigned[id(node.value)] = node.targets[0].id
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
    for call in sorted(calls, key=lambda c: (c.lineno, c.col_offset)):
        yield call, assigned.get(id(call))


def _python_flags(text: str) -> set[Found]:
    """argparse and click: `p = sub.add_parser("name")` names the command later `p.add_argument` calls
    belong to."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return set()
    commands: dict[str, str] = {}
    out: set[Found] = set()
    for call, target in _parser_calls(tree):
        func = call.func
        names = _strings(call)
        if not isinstance(func, ast.Attribute) or not names:
            continue
        if func.attr == "add_parser":
            out.add((None, "command", names[0]))
            if target:
                commands[target] = names[0]
        elif func.attr in ("add_argument", "option") and (flag := _flag_name(names)):
            owner = func.value.id if isinstance(func.value, ast.Name) else ""
            out.add((commands.get(owner), "flag", flag))
    return out


def _pattern_flags(text: str) -> set[Found]:
    out: set[Found] = {(None, "command", m[1]) for m in _COMMAND.finditer(text)}
    for m in _OPTION.finditer(text):
        long = _LONG.search(m[1])
        out.add((None, "flag", long[0] if long else m[1].split()[0]))
    out |= {(None, "flag", f"-{m[1]}") for m in _GO_FLAG.finditer(text)}
    return out


def _flags(path: str, text: str | None) -> set[Found]:
    if not text:
        return set()
    return _python_flags(text) if path.endswith(".py") else _pattern_flags(text)


def flags(files: list[Sides]) -> list[Flag]:
    out: list[Flag] = []
    for f in files:
        if not _is_product(f.path):
            continue
        old, new = _flags(f.path, f.old), _flags(f.path, f.new)
        for change, found in zip(_SIDES, (new - old, old - new), strict=True):
            for command, kind, name in sorted(found, key=lambda x: (x[1], x[0] or "", x[2])):
                out.append(Flag(file=f.path, kind=kind, command=command, name=name, change=change))
    return out


# -- names looked up while running --------------------------------------------------------------------
def run_time_lookups(files: list[Sides]) -> list[str]:
    """`path:line` of each place in the changed product files that picks a name while the program runs."""
    out: list[str] = []
    for f in files:
        if not _is_product(f.path):
            continue
        for number, line in enumerate(f.lines(new=True), 1):
            if any(p.search(line) for p in _RUN_TIME) and not line.lstrip().startswith(("#", "//")):
                out.append(f"{f.path}:{number}")
    return out
