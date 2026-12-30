"""Bugs a code review found, one test each."""

import json
import sqlite3
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from explain_this.build_lesson import BuildRefusedError, build
from explain_this.models import ConceptMap
from explain_this.server import make_server
from tests.lesson_factory import make_store_and_lesson


def test_storage_errors_are_5xx_so_the_player_keeps_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import explain_this.server as server

    def locked(*_a: object, **_k: object) -> int:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(server, "ingest", locked)
    srv = make_server(tmp_path, "p", port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        body = json.dumps(
            {
                "events": [
                    {
                        "client_id": "c",
                        "ts": "t",
                        "session_id": "s",
                        "lesson_slug": "l",
                        "kind": "lost",
                        "payload": {},
                    }
                ]
            }
        ).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/events", data=body)
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req)
        assert exc.value.code == 503
    finally:
        srv.shutdown()
        srv.server_close()


def test_build_refuses_a_cited_rev_it_cannot_read(tmp_path: Path) -> None:
    repo, conn, lesson, concepts = make_store_and_lesson(tmp_path)
    conn.execute(
        "UPDATE nodes SET attrs = json_set(attrs, '$.rev', 'deadbeefdead') "
        "WHERE key LIKE 'shop/pricing.py::apply_discount@%'"
    )
    with pytest.raises(BuildRefusedError) as exc:
        build(conn, repo, lesson, ConceptMap.model_validate(concepts), "unreadable", run_checks=False)
    assert any("cannot read" in f.message for f in exc.value.report.findings)
