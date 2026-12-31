"""Changed dependencies and settings, read from both sides of each changed manifest and config file."""

import configparser
import json
import re
import tomllib
from collections.abc import Callable, Iterable
from fnmatch import fnmatch
from pathlib import PurePosixPath
from typing import Any, cast

from explain_this.adapters.roles import file_role
from explain_this.blast.files import Sides
from explain_this.blast.index import Touched
from explain_this.blast.model import Change, Dependency, Setting

Groups = dict[str, dict[str, str]]  # group → dependency name → version or source
LOCK_FILES = frozenset(
    [
        "uv.lock",
        "poetry.lock",
        "Pipfile.lock",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "go.sum",
        "Cargo.lock",
        "Gemfile.lock",
        "composer.lock",
    ]
)
_REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)")
_GO_REQUIRE = re.compile(r"^\s*(?:require\s+)?([A-Za-z0-9][\w.\-]*\.[\w.\-/]+)\s+(v\S+)", re.MULTILINE)
_NPM_GROUPS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
_CARGO_GROUPS = ("dependencies", "dev-dependencies", "build-dependencies")
# Where each manifest keeps its dependencies: these keys are reported as dependencies, not as settings.
_DEPENDENCY_KEYS = {
    "pyproject.toml": (
        "project.dependencies",
        "project.optional-dependencies",
        "dependency-groups",
        "build-system.requires",
        "tool.uv.sources",
        "tool.poetry.dependencies",
    ),
    "package.json": _NPM_GROUPS,
    "Cargo.toml": (*_CARGO_GROUPS, "workspace.dependencies"),
}
# `token` only as a whole word of the key: `max_tokens` is a size, not a credential.
_SECRET_KEY = re.compile(
    r"(?i)secret|passw|credential|(?:api|private|access)[_-]?key|(?:^|[._-])token(?:$|[._-])"
)
# JSON holds data more often than settings (schemas, fixtures, translations): only these names are settings.
_JSON_SETTINGS = re.compile(
    r"(?i)^(\.[\w.-]+|[\w.-]*(config|settings)[\w.-]*|[\w.-]*rc|composer|manifest|firebase|vercel|angular"
    r"|deno|nx|lerna|renovate)\.json$"
)
_YAML_KEY = re.compile(r"^\s*(?:-\s+)?([A-Za-z0-9_.\-]+)\s*:\s*(.*)$")
_VALUE_WIDTH = 80


def _spec(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, sort_keys=True)


def _requirements(lines: Iterable[object]) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in lines:
        text = str(line).split("#", 1)[0].strip() if isinstance(line, str) else ""
        m = _REQUIREMENT.match(text) if text and not text.startswith("-") else None
        if m:
            out[m[1].lower().replace("_", "-")] = f"{m[2] or ''}{m[3]}".strip()
    return out


def _dict(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def _list(value: object) -> list[object]:
    return cast("list[object]", value) if isinstance(value, list) else []


def _table(data: dict[str, Any], dotted: str) -> dict[str, Any]:
    found = data
    for part in dotted.split("."):
        found = _dict(found.get(part))
    return found


def _pyproject(text: str) -> Groups:
    data = tomllib.loads(text)
    project, build = _table(data, "project"), _table(data, "build-system")
    groups: Groups = {"project.dependencies": _requirements(_list(project.get("dependencies")))}
    for prefix in ("project.optional-dependencies", "dependency-groups"):
        for name, reqs in _table(data, prefix).items():
            groups[f"{prefix}.{name}"] = _requirements(_list(reqs))
    groups["build-system.requires"] = _requirements(_list(build.get("requires")))
    for prefix in ("tool.uv.sources", "tool.poetry.dependencies"):
        groups[prefix] = {name: _spec(v) for name, v in _table(data, prefix).items()}
    return groups


def _package_json(text: str) -> Groups:
    data = _dict(json.loads(text))
    return {g: {name: _spec(v) for name, v in _table(data, g).items()} for g in _NPM_GROUPS}


def _cargo(text: str) -> Groups:
    data = tomllib.loads(text)
    groups = {g: {name: _spec(v) for name, v in _table(data, g).items()} for g in _CARGO_GROUPS}
    groups["workspace.dependencies"] = {
        name: _spec(v) for name, v in _table(data, "workspace.dependencies").items()
    }
    return groups


def _go_mod(text: str) -> Groups:
    return {"require": {m[1]: m[2] for m in _GO_REQUIRE.finditer(text)}}


def _requirements_txt(text: str) -> Groups:
    return {"requirements": _requirements(text.split("\n"))}


_MANIFESTS: dict[str, Callable[[str], Groups]] = {
    "pyproject.toml": _pyproject,
    "package.json": _package_json,
    "Cargo.toml": _cargo,
    "go.mod": _go_mod,
}


def _manifest(path: str) -> Callable[[str], Groups] | None:
    name = PurePosixPath(path).name
    if fnmatch(name, "requirements*.txt") or fnmatch(name, "constraints*.txt"):
        return _requirements_txt
    return _MANIFESTS.get(name)


def _diff[T](old: dict[str, T], new: dict[str, T]) -> list[tuple[str, Change, T | None, T | None]]:
    out: list[tuple[str, Change, T | None, T | None]] = []
    for name in sorted({*old, *new}):
        if name not in old:
            out.append((name, "added", None, new[name]))
        elif name not in new:
            out.append((name, "removed", old[name], None))
        elif old[name] != new[name]:
            out.append((name, "changed", old[name], new[name]))
    return out


def dependencies(files: list[Sides]) -> tuple[list[Dependency], list[str]]:
    """(dependency changes, manifests that could not be parsed)."""
    out: list[Dependency] = []
    unparsed: list[str] = []
    for f in files:
        parse = _manifest(f.path)
        if parse is None:
            continue
        try:
            old, new = parse(f.old) if f.old else {}, parse(f.new) if f.new else {}
        except ValueError:  # tomllib and json both raise subclasses of it
            unparsed.append(f.path)
            continue
        for group in sorted({*old, *new}):
            for name, change, before, after in _diff(old.get(group, {}), new.get(group, {})):
                out.append(
                    Dependency(file=f.path, group=group, name=name, change=change, before=before, after=after)
                )
    return out, unparsed


def lock_files(files: list[Sides]) -> list[str]:
    return [f.path for f in files if PurePosixPath(f.path).name in LOCK_FILES]


# -- settings -----------------------------------------------------------------------------------------
def _flatten(value: object, prefix: str = "") -> dict[str, object]:
    inner = _dict(value)
    if not inner:
        return {prefix: value}
    out: dict[str, object] = {}
    for key, below in inner.items():
        out.update(_flatten(below, f"{prefix}.{key}" if prefix else str(key)))
    return out


def _ini(text: str) -> dict[str, object]:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(text)
    return {f"{section}.{key}": v for section in parser.sections() for key, v in parser[section].items()}


_PARSERS: dict[str, Callable[[str], object]] = {
    ".toml": tomllib.loads,
    ".json": json.loads,
    ".ini": _ini,
    ".cfg": _ini,
}


def _is_settings(path: str) -> bool:
    p = PurePosixPath(path)
    if p.name in LOCK_FILES or p.name == "go.mod" or _manifest(path) is _requirements_txt:
        return False
    role = file_role(path)
    return role == "config" or (role == "code" and bool(_JSON_SETTINGS.search(p.name)))


def _show(key: str, value: object) -> str:
    if _SECRET_KEY.search(key):
        return "(hidden)"
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return text if len(text) <= _VALUE_WIDTH else text[: _VALUE_WIDTH - 1] + "…"


def _keys(path: str, text: str | None) -> dict[str, object]:
    """Dotted key → value, without the keys the file's dependencies live under."""
    if not text:
        return {}
    flat = _flatten(_PARSERS[PurePosixPath(path).suffix](text))
    skip = _DEPENDENCY_KEYS.get(PurePosixPath(path).name, ())
    return {
        key: value
        for key, value in flat.items()
        if key and not any(key == s or key.startswith(s + ".") for s in skip)
    }


def _line_keys(lines: list[str], numbers: frozenset[int]) -> dict[str, object]:
    """Keys written on the changed lines of a file whose format is not parsed (YAML): no nesting."""
    out: dict[str, object] = {}
    for n in sorted(numbers):
        m = _YAML_KEY.match(lines[n - 1]) if 0 < n <= len(lines) else None
        if m and not lines[n - 1].lstrip().startswith("#"):
            out[m[1]] = m[2].strip()
    return out


def _file_settings(f: Sides, touched: Touched) -> list[Setting]:
    """Values are compared before a secret-looking one is hidden, so its change is still reported."""
    suffix = PurePosixPath(f.path).suffix
    if suffix in _PARSERS:
        old, new = _keys(f.path, f.old), _keys(f.path, f.new)
    elif suffix in (".yaml", ".yml"):
        old = _line_keys(f.lines(new=False), touched.old.get(f.path, frozenset()))
        new = _line_keys(f.lines(new=True), touched.new.get(f.path, frozenset()))
    else:
        whole: Change = "added" if f.old is None else "removed" if f.new is None else "changed"
        return [Setting(file=f.path, key=None, change=whole, before=None, after=None)]
    return [
        Setting(
            file=f.path,
            key=key,
            change=change,
            before=None if change == "added" else _show(key, before),
            after=None if change == "removed" else _show(key, after),
        )
        for key, change, before, after in _diff(old, new)
    ]


def settings(files: list[Sides], touched: Touched) -> tuple[list[Setting], list[str]]:
    """(setting changes, config files that could not be parsed)."""
    out: list[Setting] = []
    unparsed: list[str] = []
    for f in files:
        if not _is_settings(f.path):
            continue
        try:
            out += _file_settings(f, touched)
        except (ValueError, configparser.Error):
            unparsed.append(f.path)
    return out, unparsed
