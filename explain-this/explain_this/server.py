"""Localhost lesson server: 127.0.0.1 only, static lessons, POST /api/events → learner.db, and
the lesson desk, through which a change map's page asks for a lesson or a review."""

import html
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast
from urllib.parse import parse_qs, unquote, urlsplit

from explain_this.changemap.lessons import Shelf
from explain_this.desk import ASKS, STATE, LessonDesk
from explain_this.learner.ingest import EventError, ingest
from explain_this.store.db import open_learner

CSP = (
    "default-src 'none'; script-src 'self' file:; style-src 'self' file:; img-src 'self' data: file:; "
    "media-src 'self' file:; font-src 'self' file:; connect-src 'self'; base-uri 'none'; form-action 'none'"
)
MAX_BODY = 1_000_000
EVENTS = "/api/events"
_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}


class _Handler(BaseHTTPRequestHandler):
    server_version = "explain-this"
    root: Path = Path()
    project: str = ""
    desk: LessonDesk | None = None

    def log_message(self, format: str, *args: object) -> None:
        del format, args

    def _send(self, code: int, body: bytes, ctype: str = "text/plain; charset=utf-8") -> None:
        self.send_response(code)
        headers = (
            ("Content-Type", ctype),
            ("Content-Length", str(len(body))),
            ("Content-Security-Policy", CSP),
            ("X-Content-Type-Options", "nosniff"),
            ("Cache-Control", "no-store"),
            ("Referrer-Policy", "no-referrer"),
            ("Cross-Origin-Resource-Policy", "same-origin"),  # no <script src> reads of lesson.js elsewhere
            ("X-Frame-Options", "DENY"),  # nobody else's page can lay ours under a click
        )
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _origins(self) -> set[str]:
        port = int(getattr(self.server, "server_port", 0))  # set by HTTPServer.server_bind
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in self._origins()

    def _fetch_site_ok(self) -> bool:
        """Browsers say who asked: only our own pages or the address bar may read lessons (cited source)."""
        return self.headers.get("Sec-Fetch-Site", "none") in {"same-origin", "none"}

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        return origin is None or origin.removeprefix("http://") in self._origins()

    def _own_page(self) -> bool:
        """Whether a page of ours sent this POST, for the routes that can spend model calls or start a
        program. A browser names the page's origin on every POST a script sends, and lets no other site send
        this content type without asking us first, which this server never grants."""
        return (
            self.headers.get("Origin") == f"http://{self.headers.get('Host')}"
            and self.headers.get("Sec-Fetch-Site", "same-origin") == "same-origin"
            and self.headers.get("Content-Type") == "application/json"
        )

    def _drain(self, length: int) -> None:
        """Read (bounded) what the client sent so it sees our 413 instead of a connection reset."""
        remaining = min(length, 16 * MAX_BODY)
        while remaining > 0 and (chunk := self.rfile.read(min(remaining, 65536))):
            remaining -= len(chunk)

    def _resolve(self, raw: str) -> Path | None:
        try:
            target = (self.root / unquote(urlsplit(raw).path).lstrip("/")).resolve()
        except (ValueError, OSError):  # e.g. an embedded NUL byte
            return None
        return target if target.is_file() and target.is_relative_to(self.root) else None

    def _name(self, folder: str) -> str:
        """A lesson on one area is named by its map and the area: its folder ends in a digest."""
        lesson = Shelf(self.root, self.project).record(folder)
        return folder if lesson is None else f"{lesson.map}: {lesson.title}"

    def _index(self) -> bytes:
        links = "".join(
            f'<li><a href="/{html.escape(p.name)}/index.html">{html.escape(self._name(p.name))}</a></li>'
            for p in sorted(self.root.iterdir())
            if (p / "index.html").exists()
        )
        return f"<!doctype html><title>Lessons</title><ul>{links}</ul>".encode()

    def do_GET(self) -> None:
        if not (self._host_ok() and self._fetch_site_ok()):
            self._send(403, b"forbidden")
        elif urlsplit(self.path).path == "/":
            self._send(200, self._index(), "text/html; charset=utf-8")
        elif self.desk is not None and urlsplit(self.path).path == STATE:
            wanted = parse_qs(urlsplit(self.path).query).get("map", [""])[0]
            self._send_json(200, self.desk.shown(wanted))
        elif (target := self._resolve(self.path)) is None:
            self._send(404, b"not found")
        else:
            self._send(200, target.read_bytes(), _TYPES.get(target.suffix, "application/octet-stream"))

    def do_POST(self) -> None:
        raw_length = self.headers.get("Content-Length", "0") or "0"
        if not raw_length.isdigit():
            self._send(400, b"bad Content-Length")
            return
        length = int(raw_length)
        path = urlsplit(self.path).path
        if (refusal := self._refusal(path, length)) is not None:
            self._drain(length)
            self._send(*refusal)
        elif self.desk is not None and path != EVENTS:
            self._send_json(*self.desk.answer(path, self.rfile.read(length)))
        else:
            self._post_events(length)

    def _refusal(self, path: str, length: int) -> tuple[int, bytes] | None:
        if not (self._host_ok() and self._origin_ok()):
            return 403, b"forbidden"
        if path != EVENTS:
            if self.desk is None or path not in ASKS:
                return 404, b"not found"
            if not self._own_page():
                return 403, b"forbidden"
        return (413, b"too large") if length > MAX_BODY else None

    def _send_json(self, code: int, body: dict[str, object]) -> None:
        self._send(code, json.dumps(body).encode(), "application/json")

    def _post_events(self, length: int) -> None:
        try:
            events = list(json.loads(self.rfile.read(length))["events"])
        except (ValueError, KeyError, TypeError) as exc:
            self._send(400, str(exc).encode())
            return
        try:
            stored, rejected = ingest_each(open_learner(), self.project, events)
            Shelf(self.root, self.project).refresh(_ended(events))
        except (sqlite3.Error, OSError) as exc:  # locked or full: transient, so the player keeps the batch
            self._send(503, f"storage unavailable: {exc}".encode())
            return
        self._send_json(200, {"stored": stored, "rejected": rejected})


def _ended(events: list[object]) -> set[str]:
    """The lessons these events say were finished."""
    named = [cast(dict[str, object], e) for e in events if isinstance(e, dict)]
    return {str(e.get("lesson_slug")) for e in named if e.get("kind") == "session_end"}


def ingest_each(
    conn: sqlite3.Connection, project: str, events: list[object]
) -> tuple[int, list[dict[str, str]]]:
    """Store every valid event; report the invalid ones so the player can drop them instead of retrying a
    batch forever (one bad event must not block the rest). Storage errors propagate: they are not the
    event's fault and the batch must be retried."""
    stored = 0
    rejected: list[dict[str, str]] = []
    for e in events:
        try:
            stored += ingest(conn, project, [e])  # type: ignore[list-item]
        except (EventError, TypeError, KeyError) as exc:
            cid = cast(dict[str, object], e).get("client_id") if isinstance(e, dict) else None
            rejected.append({"client_id": str(cid), "error": str(exc)})
    return stored, rejected


def make_server(
    lessons_root: Path, project: str, port: int = 8765, desk: LessonDesk | None = None
) -> ThreadingHTTPServer:
    """Serve on 127.0.0.1 only. The handler is bound to this lessons root and project, and with a `desk`
    takes requests for lessons."""
    bound = {"root": lessons_root.resolve(), "project": project, "desk": desk}
    handler = type("BoundHandler", (_Handler,), bound)
    return ThreadingHTTPServer(("127.0.0.1", port), handler)
