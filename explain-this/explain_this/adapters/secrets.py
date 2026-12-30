"""Files that likely hold credentials: never indexed, snapshotted or sent to a model."""

from fnmatch import fnmatch
from pathlib import PurePosixPath

SECRET_GLOBS = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    "credentials",
    ".netrc",
    ".npmrc",
    ".pypirc",
    "*.tfvars",
    "*.env",
    ".envrc",
    ".git-credentials",
    ".pgpass",
    ".htpasswd",
)
# Names that hold secrets as data, but are plain source code with a code suffix (secrets.py).
_NAME_GLOBS = (
    "credentials.*",
    "*-credentials.*",
    "*_credentials.*",
    "secrets.*",
    ".secrets*",
    "service-account*",
)
_CODE_SUFFIXES = frozenset(
    [
        ".py",
        ".pyi",
        ".go",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".java",
        ".rs",
        ".c",
        ".h",
        ".cc",
        ".cpp",
        ".hpp",
        ".cs",
        ".rb",
        ".php",
        ".kt",
        ".swift",
        ".scala",
        ".sh",
        ".bash",
    ]
)
_SAFE = (".env.example", ".env.sample", ".env.template", ".env.dist")
SECRET_REASON = "looks like a secret (keys, credentials, .env); never indexed or sent"


def is_secret_like(path: str) -> bool:
    name = PurePosixPath(path).name.lower()  # .ENV is .env
    if name in _SAFE:
        return False
    if any(fnmatch(name, g) for g in SECRET_GLOBS):
        return True
    return PurePosixPath(name).suffix not in _CODE_SUFFIXES and any(fnmatch(name, g) for g in _NAME_GLOBS)
