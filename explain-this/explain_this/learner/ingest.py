"""Validate and store learning events from the player."""

import json
import sqlite3
from collections.abc import Callable, Mapping

EVENT_KINDS = frozenset(
    {
        "session_start",
        "session_end",
        "step_enter",
        "step_leave",
        "step_rating",
        "lesson_rating",
        "lost",
        "wrong",
        "answer",
        "question_rating",
        "segment",
        "term",
    }
)
_PHASES = {"pre", "lesson", "review"}
_FORMATS = {"multiple_choice", "short_answer", "click_lines", "order_steps", "flashcard"}


class EventError(ValueError):
    pass


def _str(e: Mapping[str, object], key: str, required: bool = True) -> str | None:
    value = e.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value:
        raise EventError(f"event field {key!r} must be a non-empty string")
    return value


def _is_num(v: object) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def _is_str(v: object) -> bool:
    return isinstance(v, str)


def _opt(e: Mapping[str, object], key: str, ok: Callable[[object], bool]) -> None:
    v = e.get(key)
    if v is not None and not ok(v):
        raise EventError(f"event field {key!r} has an unsupported type")


def _check_answer(p: Mapping[str, object]) -> None:
    _opt(p, "correct", _is_num)
    _opt(p, "latency_ms", _is_num)
    if p.get("phase") not in _PHASES or p.get("format") not in _FORMATS:
        raise EventError("answer needs a valid phase and format")
    if p.get("graded_by") not in ("page", "self"):
        raise EventError("graded_by must be page or self")
    conf = p.get("confidence")
    if conf is not None and (isinstance(conf, bool) or conf not in (1, 2, 3, 4)):
        raise EventError("confidence must be 1-4")
    rating = p.get("fsrs_rating")
    if isinstance(rating, bool) or rating not in (1, 2, 3, 4):
        raise EventError("fsrs_rating must be 1-4")


def _check(e: Mapping[str, object]) -> None:
    for key in ("client_id", "ts", "session_id", "lesson_slug"):
        _str(e, key)
    for key in ("step_id", "question_id", "build"):
        _opt(e, key, _is_str)
    if e.get("kind") not in EVENT_KINDS:
        raise EventError(f"unknown event kind {e.get('kind')!r}")
    payload = e.get("payload", {})
    if not isinstance(payload, dict):
        raise EventError("payload must be an object")
    if e["kind"] == "answer":
        _str(e, "question_id")
        _check_answer(payload)  # type: ignore[arg-type]
    if e["kind"] == "question_rating":
        rating = payload.get("rating")  # type: ignore[union-attr]
        if isinstance(rating, bool) or rating not in (1, -1):
            raise EventError("rating must be 1 or -1")
        _opt(payload, "answered_correctly", _is_num)  # type: ignore[arg-type]


_EVENT_SQL = (
    "INSERT OR IGNORE INTO events(client_id, ts, session_id, project_id, lesson_slug, step_id, "
    "question_id, kind, payload, build) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_ANSWER_SQL = (
    "INSERT INTO answers(ts, session_id, project_id, lesson_slug, question_id, phase, format, "
    "response, correct, graded_by, confidence, latency_ms, fsrs_rating, build) "
    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
)
_RATING_SQL = (
    "INSERT INTO question_ratings(ts, project_id, lesson_slug, question_id, rating, reasons, "
    "answered_correctly, build) VALUES (?,?,?,?,?,?,?,?)"
)


def _store_answer(
    conn: sqlite3.Connection, project_id: str, e: Mapping[str, object], p: dict[str, object]
) -> None:
    conn.execute(
        _ANSWER_SQL,
        (
            e["ts"],
            e["session_id"],
            project_id,
            e["lesson_slug"],
            e["question_id"],
            p["phase"],
            p["format"],
            json.dumps(p.get("response")),
            p.get("correct"),
            p["graded_by"],
            p.get("confidence"),
            p.get("latency_ms"),
            p["fsrs_rating"],
            e.get("build"),
        ),
    )


def _store_rating(
    conn: sqlite3.Connection, project_id: str, e: Mapping[str, object], p: dict[str, object]
) -> None:
    conn.execute(
        _RATING_SQL,
        (
            e["ts"],
            project_id,
            e["lesson_slug"],
            e.get("question_id") or "",
            p["rating"],
            json.dumps(p.get("reasons", [])),
            p.get("answered_correctly"),
            e.get("build"),
        ),
    )


def _store(conn: sqlite3.Connection, project_id: str, e: Mapping[str, object]) -> bool:
    payload: dict[str, object] = dict(e.get("payload") or {})  # type: ignore[arg-type]
    cur = conn.execute(
        _EVENT_SQL,
        (
            e["client_id"],
            e["ts"],
            e["session_id"],
            project_id,
            e["lesson_slug"],
            e.get("step_id"),
            e.get("question_id"),
            e["kind"],
            json.dumps(payload),
            e.get("build"),
        ),
    )
    if cur.rowcount == 0:
        return False
    if e["kind"] == "answer":
        _store_answer(conn, project_id, e, payload)
    elif e["kind"] == "question_rating":
        _store_rating(conn, project_id, e, payload)
    return True


def ingest(conn: sqlite3.Connection, project_id: str, events: list[dict[str, object]]) -> int:
    for e in events:
        if not isinstance(e, dict):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise EventError("each event must be an object")
        _check(e)
    conn.execute("BEGIN")
    try:
        stored = sum(_store(conn, project_id, e) for e in events)
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
    return stored
