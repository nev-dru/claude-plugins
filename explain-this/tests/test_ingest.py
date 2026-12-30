import json
from pathlib import Path

import pytest

from explain_this.cli import main
from explain_this.learner.ingest import EventError, ingest
from explain_this.store.db import get_meta, open_learner


def ev(kind: str, cid: str, **extra: object) -> dict[str, object]:
    base: dict[str, object] = {
        "client_id": cid,
        "ts": "2026-10-11T10:00:00Z",
        "session_id": "s1",
        "lesson_slug": "l1",
        "kind": kind,
        "payload": {},
    }
    base.update(extra)
    return base


ANSWER = {
    "phase": "lesson",
    "format": "multiple_choice",
    "response": "a",
    "correct": 1,
    "graded_by": "page",
    "confidence": 3,
    "latency_ms": 4200,
    "fsrs_rating": 3,
}


def test_learner_migrations_applied() -> None:
    assert get_meta(open_learner(), "schema_version") == "4"


def test_ingest_routes_answers_and_ratings() -> None:
    conn = open_learner()
    n = ingest(
        conn,
        "p1",
        [
            ev("step_enter", "c1", step_id="s1"),
            ev("answer", "c2", question_id="q1", payload=ANSWER),
            ev(
                "question_rating",
                "c3",
                question_id="q1",
                payload={"rating": -1, "reasons": ["trivia"], "answered_correctly": 1},
            ),
        ],
    )
    assert n == 3
    assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 3
    row = conn.execute(
        "SELECT phase, format, correct, graded_by, confidence, fsrs_rating FROM answers"
    ).fetchone()
    assert tuple(row) == ("lesson", "multiple_choice", 1.0, "page", 3, 3)
    rating = conn.execute("SELECT rating, reasons, answered_correctly FROM question_ratings").fetchone()
    assert (rating[0], json.loads(rating[1]), rating[2]) == (-1, ["trivia"], 1.0)


def test_answers_and_ratings_keep_their_build() -> None:
    """report --by commit joins answers and ratings to builds; they must carry the build id."""
    conn = open_learner()
    ingest(
        conn,
        "p1",
        [
            ev("answer", "b1", question_id="q1", payload=ANSWER, build="B7"),
            ev("question_rating", "b2", question_id="q1", payload={"rating": 1}, build="B7"),
        ],
    )
    assert conn.execute("SELECT build FROM answers").fetchone()[0] == "B7"
    assert conn.execute("SELECT build FROM question_ratings").fetchone()[0] == "B7"


def test_duplicate_client_ids_are_skipped() -> None:
    conn = open_learner()
    assert ingest(conn, "p1", [ev("lost", "c9", step_id="s2")]) == 1
    assert ingest(conn, "p1", [ev("lost", "c9", step_id="s2")]) == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "nonsense"},
        {"client_id": ""},
        {"payload": "not an object"},
        {"kind": "answer", "payload": {**ANSWER, "graded_by": "robot"}},
        {"kind": "answer", "payload": {**ANSWER, "confidence": 9}},
        {"kind": "question_rating", "payload": {"rating": 5, "reasons": []}},
    ],
)
def test_invalid_events_rejected_and_nothing_written(bad: dict[str, object]) -> None:
    conn = open_learner()
    good = ev("lost", "ok1")
    broken = {**ev("lost", "bad1", question_id="q1"), **bad}
    with pytest.raises(EventError):
        ingest(conn, "p1", [good, broken])
    assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 0


def test_import_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = tmp_path / "feedback.json"
    f.write_text(json.dumps({"project_id": "p1", "events": [ev("lost", "i1", step_id="s1")]}))
    assert main(["import", str(f)]) == 0
    assert "stored 1" in capsys.readouterr().out
    assert main(["import", str(f)]) == 0
    assert "stored 0" in capsys.readouterr().out


def test_term_lookups_are_stored() -> None:
    conn = open_learner()
    assert ingest(conn, "p1", [ev("term", "t1", step_id="s1", payload={"term": "concept map"})]) == 1
    assert conn.execute("SELECT kind FROM events").fetchone()[0] == "term"
