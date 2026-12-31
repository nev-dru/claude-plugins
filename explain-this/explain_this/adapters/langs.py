from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal

from explain_this.adapters import grammars

_EXT = {
    ".py": "python",
    ".pyi": "python",
    ".go": "go",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".java": "java",
    ".rs": "rust",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".cs": "csharp",
    ".rb": "ruby",
    ".php": "php",
    ".kt": "kotlin",
    ".swift": "swift",
    ".scala": "scala",
    ".sql": "sql",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".tf": "hcl",
    ".hcl": "hcl",
    ".sh": "bash",
    ".bash": "bash",
    ".toml": "toml",
    ".json": "json",
}
_SHEBANG = {"python": "python", "bash": "bash", "sh": "bash", "node": "javascript"}


@dataclass(frozen=True)
class LangInfo:
    language: str | None
    tier: Literal[1, 2, 3]
    hint: str | None


def language_of(path: str, first_line: str = "") -> str | None:
    ext = PurePosixPath(path).suffix.lower()
    if ext in _EXT:
        return _EXT[ext]
    if first_line.startswith("#!"):
        for word, lang in _SHEBANG.items():
            if word in first_line:
                return lang
    return None


def classify(path: str, first_line: str = "") -> LangInfo:
    language = language_of(path, first_line)
    if language is None:
        return LangInfo(None, 3, None)
    if not grammars.has_tags(language):
        return LangInfo(language, 3, None)
    if not grammars.available(language):
        return LangInfo(language, 3, f"explain-this setup --grammars {language}")
    return LangInfo(language, 1 if language == "python" else 2, None)
