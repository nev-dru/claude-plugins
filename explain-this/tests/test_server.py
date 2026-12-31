import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from explain_this.server import CSP, make_server
from explain_this.store.db import open_learner


@pytest.fixture
def server(tmp_path: Path) -> Iterator[str]:
    root = tmp_path / "lessons"
    (root / "l1").mkdir(parents=True)
    (root / "l1" / "index.html").write_text("<p>hi</p>")
    (tmp_path / "secret.db").write_text("nope")
    srv = make_server(root, "p1", port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def request(
    url: str, data: bytes | None = None, headers: dict[str, str] | None = None
) -> tuple[int, bytes, dict[str, str]]:
    req = urllib.request.Request(
        url, data=data, headers=headers or {}, method="POST" if data is not None else "GET"
    )
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, res.read(), dict(res.headers)
    except urllib.error.HTTPError as err:
        return err.code, err.read(), dict(err.headers)


def event(cid: str) -> dict[str, object]:
    return {
        "client_id": cid,
        "ts": "2026-10-11T10:00:00Z",
        "session_id": "s",
        "lesson_slug": "l1",
        "kind": "lost",
        "payload": {},
    }


def test_binds_loopback_only(tmp_path: Path) -> None:
    srv = make_server(tmp_path, "p1", port=0)
    assert srv.server_address[0] == "127.0.0.1"
    srv.server_close()


def test_static_with_security_headers(server: str) -> None:
    status, body, headers = request(server + "/l1/index.html")
    assert status == 200 and body == b"<p>hi</p>"
    assert headers["Content-Security-Policy"] == CSP and headers["X-Content-Type-Options"] == "nosniff"


def test_index_lists_lessons(server: str) -> None:
    status, body, _ = request(server + "/")
    assert status == 200 and b'href="/l1/index.html"' in body


@pytest.mark.parametrize(
    "path", ["/../secret.db", "/l1/../../secret.db", "/%2e%2e/secret.db", "/l1/missing.js"]
)
def test_traversal_and_missing_are_404(server: str, path: str) -> None:
    assert request(server + path)[0] == 404


def test_post_events_stores(server: str) -> None:
    body = json.dumps({"events": [event("e1"), event("e2")]}).encode()
    status, out, _ = request(server + "/api/events", body, {"Content-Type": "application/json"})
    assert status == 200 and json.loads(out) == {"stored": 2, "rejected": []}
    assert open_learner().execute("SELECT count(*) FROM events WHERE project_id='p1'").fetchone()[0] == 2


@pytest.mark.parametrize(
    "body,headers,code",
    [
        (b"not json", {}, 400),
        (b"x" * 1_000_001, {}, 413),
        (json.dumps({"events": []}).encode(), {"Origin": "http://evil.example"}, 403),
        (json.dumps({"events": []}).encode(), {"Host": "evil.example"}, 403),
    ],
)
def test_bad_posts_rejected_and_server_survives(
    server: str, body: bytes, headers: dict[str, str], code: int
) -> None:
    assert request(server + "/api/events", body, headers)[0] == code
    assert request(server + "/")[0] == 200
    assert open_learner().execute("SELECT count(*) FROM events").fetchone()[0] == 0


def test_bad_events_are_rejected_individually_and_good_ones_stored(server: str) -> None:
    body = json.dumps({"events": [event("good1"), {"kind": "nonsense", "client_id": "bad1"}]}).encode()
    status, out, _ = request(server + "/api/events", body)
    result = json.loads(out)
    assert status == 200 and result["stored"] == 1
    assert [r["client_id"] for r in result["rejected"]] == ["bad1"]


def test_responses_forbid_cross_origin_embedding(server: str) -> None:
    assert request(server + "/l1/index.html")[2]["Cross-Origin-Resource-Policy"] == "same-origin"


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_get_from_another_site_is_403(server: str, site: str) -> None:
    """Another page (even another localhost port) must not read cited source via <script src=lesson.js>."""
    status, body, _ = request(server + "/l1/index.html", headers={"Sec-Fetch-Site": site})
    assert status == 403 and b"hi" not in body


@pytest.mark.parametrize("site", ["same-origin", "none"])
def test_get_from_own_pages_or_address_bar_is_allowed(server: str, site: str) -> None:
    assert request(server + "/l1/index.html", headers={"Sec-Fetch-Site": site})[0] == 200
