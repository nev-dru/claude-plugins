"""What kind of file a path is: code that ships, a test, made-up test data, docs or config. The learner must
know which, or a pretend shop in a fixture reads like the product. Path rules only: no file is read."""

import posixpath
import re
from pathlib import PurePosixPath
from typing import Literal

Role = Literal["code", "test", "test data", "docs", "config"]
ROLES: tuple[Role, ...] = ("code", "test", "test data", "config", "docs")
_DATA_DIRS = {
    "fixtures",
    "fixture",
    "testdata",
    "test_data",
    "recorded",
    "snapshots",
    "__snapshots__",
    "golden",
    "cassettes",
}
_TEST_DIRS = {"tests", "test", "__tests__"}
_SPEC_DIRS = {"spec", "specs"}
_CODE = {
    ".py",
    ".go",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".cjs",
    ".mjs",
    ".java",
    ".kt",
    ".rs",
    ".rb",
    ".php",
    ".cs",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".swift",
    ".scala",
    ".sh",
    ".sql",
}
_DOCS = {".md", ".rst", ".adoc"}
_CONFIG = {".toml", ".yaml", ".yml", ".ini", ".cfg", ".lock"}
_CONFIG_NAMES = {
    "Makefile",
    "Dockerfile",
    "package.json",
    "package-lock.json",
    "go.mod",
    "go.sum",
    ".gitignore",
    "openapi.json",
    "swagger.json",
}


_TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]+\.py$|_test\.(py|go)$|\.(test|spec)\.[cm]?[jt]sx?$|Test\.java$"
    r"|(^|/)conftest\.py$"
)


def is_test_path(path: str) -> bool:
    """Whether code in this file is test code: what links may come from but, by name alone, never go to."""
    return bool(_TEST_PATH.search(path))


def _says(word: str, name: str) -> bool:
    return name.split(".")[0].endswith(f"_{word}") or f".{word}." in name


def _is_test_name(name: str) -> bool:
    return name.startswith("test_") or _says("test", name)


def _among_tests(dirs: set[str], name: str) -> bool:
    return bool(dirs & _TEST_DIRS) or _is_test_name(name) or name == "conftest.py"


def _among_specs(dirs: set[str], name: str) -> bool:
    return bool(dirs & _SPEC_DIRS) or _says("spec", name)


def _by_folder(dirs: set[str], suffix: str) -> Role:
    if "docs" in dirs:
        return "docs"
    return "test data" if "samples" in dirs and suffix not in _CODE else "code"


def file_role(path: str) -> Role:
    p = PurePosixPath(path)
    dirs = {d.lower() for d in p.parts[:-1]}
    suffix = p.suffix.lower()
    test: Role = "test" if suffix in _CODE else "test data"
    if dirs & _DATA_DIRS:
        return "test data"
    if suffix in _DOCS:  # before the test folders: docs/…/specs/ holds documents, not tests
        return "docs"
    if _among_tests(dirs, p.name):
        return test
    if p.name in _CONFIG_NAMES or suffix in _CONFIG:  # before specs/, where an API description also lives
        return "config"
    if _among_specs(dirs, p.name):
        return test
    return _by_folder(dirs, suffix)


def is_test_file(path: str) -> bool:
    """Whether a test runner would collect this file: a test by its own name, not a helper beside tests."""
    name = PurePosixPath(path).name
    return file_role(path) == "test" and (_is_test_name(name) or _says("spec", name))


def _summary(paths: list[str]) -> str:
    if len(paths) <= 4:
        return ", ".join(paths)
    common = posixpath.commonpath(paths)
    return f"{len(paths)} files" + (f" in {common}/" if common else "")


def files_by_role(paths: list[str]) -> str:
    groups: dict[str, list[str]] = {}
    for p in paths:
        groups.setdefault(file_role(p), []).append(p)
    return "\n".join(f"- {role}: {_summary(groups[role])}" for role in ROLES if role in groups)
