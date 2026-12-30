"""A whole hand-written lesson, on the last commit of the edge_links fixture repository."""

import json
from pathlib import Path
from typing import Any

from explain_this.adapters.code import CodeAdapter
from explain_this.build_lesson import build
from explain_this.models import ConceptMap
from explain_this.paths import store_path
from explain_this.store.db import open_store
from tests.repo_builder import build_repo

_FILES = Path(__file__).parent / "fixtures" / "sample"
REPO = "edge_links"


def sample_lesson() -> dict[str, Any]:
    return json.loads((_FILES / "lesson.json").read_text())


def sample_concepts() -> ConceptMap:
    return ConceptMap.model_validate_json((_FILES / "concepts.json").read_text())


def build_sample(tmp_path: Path, lesson: dict[str, Any], slug: str) -> Path:
    """`lesson` built into this test's EXPLAIN_THIS_HOME, on the repository `tmp_path / REPO`."""
    repo = build_repo(REPO, tmp_path)
    conn = open_store(store_path(repo))
    CodeAdapter(repo).load(str(repo), conn)
    return build(conn, repo, lesson, sample_concepts(), slug)
