import hashlib
import os
import re
from pathlib import Path

_DEFAULT_HOME = Path.home() / ".local" / "share" / "explain-this"


def data_home() -> Path:
    return Path(os.environ.get("EXPLAIN_THIS_HOME", str(_DEFAULT_HOME)))


def grammar_cache() -> Path:
    return Path(os.environ.get("EXPLAIN_THIS_GRAMMARS", str(_DEFAULT_HOME / "grammars")))


def learner_db_path() -> Path:
    return data_home() / "learner.db"


def project_id(repo: Path) -> str:
    resolved = repo.resolve()
    slug = re.sub(r"[^a-z0-9]+", "-", resolved.name.lower()).strip("-") or "project"
    digest = hashlib.sha256(str(resolved).encode()).hexdigest()[:8]
    return f"{slug}-{digest}"


def project_dir(repo: Path) -> Path:
    return data_home() / "projects" / project_id(repo)


def store_path(repo: Path) -> Path:
    return project_dir(repo) / "store.db"
