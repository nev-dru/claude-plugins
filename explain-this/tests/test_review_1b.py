"""Bugs a code review found, one test each."""

import copy
import json
import socket
import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from explain_this.build_lesson import BuildRefusedError, build
from explain_this.cli import main
from explain_this.learner.ingest import EventError, ingest
from explain_this.models import ConceptMap
from explain_this.paths import project_dir
from explain_this.server import ingest_each, make_server
from explain_this.store.db import open_learner
from tests.lesson_factory import make_store_and_lesson


def ev(**extra: object) -> dict[str, object]:
    base: dict[str, object] = {
        "client_id": "c1",
        "ts": "2026-10-11T10:00:00Z",
        "session_id": "s",
        "lesson_slug": "l",
        "kind": "lost",
        "payload": {},
    }
    base.update(extra)
    return base


ANSWER = {
    "phase": "lesson",
    "format": "short_answer",
    "response": "x",
    "correct": 1,
    "graded_by": "page",
    "confidence": 3,
    "latency_ms": 10,
    "fsrs_rating": 3,
}


# I2: unstorable values are validation errors, never crashes
@pytest.mark.parametrize(
    "bad",
    [
        {"step_id": {}},
        {"question_id": ["q"]},
        {"kind": "answer", "question_id": "q", "payload": {**ANSWER, "correct": "yes"}},
        {"kind": "answer", "question_id": "q", "payload": {**ANSWER, "latency_ms": {}}},
        {"kind": "answer", "question_id": "q", "payload": {**ANSWER, "confidence": True}},
        {"kind": "answer", "question_id": "q", "payload": {**ANSWER, "fsrs_rating": True}},
    ],
)
def test_unstorable_values_are_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(EventError):
        ingest(open_learner(), "p", [ev(**bad)])


def test_ingest_each_lets_storage_errors_propagate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Storage errors are not the event's fault: they reach the handler (503) so the batch is retried."""
    import explain_this.server as server

    def boom(*_a: object, **_k: object) -> int:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(server, "ingest", boom)
    with pytest.raises(sqlite3.OperationalError):
        ingest_each(open_learner(), "p", [ev()])


# I5: events carry the build that produced them
def test_events_record_their_build() -> None:
    conn = open_learner()
    ingest(conn, "p", [ev(build="2026-10-11T09:00:00Z")])
    assert conn.execute("SELECT build FROM events").fetchone()[0] == "2026-10-11T09:00:00Z"


# I6: worktree lessons whose files changed after adapt are not built
def test_build_refuses_stale_worktree_views(tmp_path: Path) -> None:
    repo, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    from explain_this.adapters.code import CodeAdapter

    (repo / "shop" / "pricing.py").write_text((repo / "shop" / "pricing.py").read_text() + "\n# wip\n")
    CodeAdapter(repo).load(str(repo), conn)  # adapt the uncommitted change: units become wt-
    row = conn.execute("SELECT key FROM nodes WHERE key LIKE 'shop/pricing.py::apply_discount@%'").fetchone()
    data: Any = copy.deepcopy(lesson)
    data["steps"][0]["claims"][0]["citations"][0]["unit_id"] = row[0]
    (repo / "shop" / "pricing.py").write_text(
        "# edited after adapt\n" + (repo / "shop" / "pricing.py").read_text()
    )
    with pytest.raises(BuildRefusedError):
        build(conn, repo, data, ConceptMap.model_validate(concepts), "stale", run_checks=False)


def test_lesson_js_carries_stale_flag(tmp_path: Path) -> None:
    repo, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    out = build(conn, repo, lesson, ConceptMap.model_validate(concepts), "fresh", run_checks=False)
    payload = json.loads(
        (out / "lesson.js").read_text().removeprefix("window.EXPLAIN = ").rstrip().rstrip(";")
    )
    assert payload["meta"]["stale"] is False


# --slug is sanitised
def test_slug_cannot_escape_lessons_dir(tmp_path: Path) -> None:
    repo, _, lesson, concepts = make_store_and_lesson(tmp_path)
    (tmp_path / "lesson.json").write_text(json.dumps(lesson))
    (tmp_path / "concepts.json").write_text(json.dumps(concepts))
    assert main(["adapt", "--repo", str(repo)]) == 0
    assert (
        main(["build", str(tmp_path / "lesson.json"), "--repo", str(repo), "--no-run", "--slug", "../../x"])
        == 0
    )
    assert (project_dir(repo) / "lessons" / "x" / "index.html").exists()


# server: malformed Content-Length and NUL paths
@pytest.fixture
def port(tmp_path: Path) -> Iterator[int]:
    (tmp_path / "l").mkdir()
    srv = make_server(tmp_path, "p", port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def raw(port: int, request: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(request)
        return s.recv(4096)


@pytest.mark.parametrize("length", [b"abc", b"-1"])
def test_bad_content_length_is_400(port: int, length: bytes) -> None:
    req = b"POST /api/events HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Length: %s\r\n\r\n" % (port, length)
    assert raw(port, req).startswith(b"HTTP/1.0 400")


def test_nul_in_path_is_404(port: int) -> None:
    assert raw(port, b"GET /l/%%00x HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % port).startswith(
        b"HTTP/1.0 404"
    )
