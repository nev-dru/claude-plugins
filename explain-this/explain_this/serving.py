"""`explain-this serve`: where the server listens, and the page it opens."""

import signal
import sys
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path

from explain_this.changemap.lessons import Shelf
from explain_this.changemap.page import refresh_pages
from explain_this.desk import LessonDesk
from explain_this.paths import project_dir, project_id
from explain_this.server import make_server

USUAL_PORT = 8765  # the browser remembers a page's theme and unsent answers by its address


def _listen(repo: Path, port: int | None, desk: LessonDesk) -> ThreadingHTTPServer:
    root = project_dir(repo) / "lessons"
    root.mkdir(parents=True, exist_ok=True)
    try:
        return make_server(root, project_id(repo), USUAL_PORT if port is None else port, desk)
    except OSError:
        if port is not None:
            raise
        return make_server(root, project_id(repo), 0, desk)


def serve(repo: Path, port: int | None, map_slug: str | None, opens: bool) -> int:
    """Serve this project's maps and lessons until told to end. Without a `port`, another repository's
    server may have the usual one, so any free one does."""
    if map_slug and Shelf.of(repo).read_map(map_slug) is None:
        print(f"There is no change map named {map_slug} of this repository.", file=sys.stderr)
        return 2
    desk = LessonDesk(repo)
    try:
        srv = _listen(repo, port, desk)
    except OSError as exc:
        print(f"cannot serve on port {port}: {exc.strerror}", file=sys.stderr)
        return 2
    refresh_pages(repo)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    # Flushed: a session that runs this in the background reads the address from a file.
    print(f"serving {project_dir(repo) / 'lessons'} at {url} (Ctrl+C to stop)", flush=True)
    if map_slug:
        url += f"{map_slug}/index.html"
        print(f"change map: {url}", flush=True)
    if opens:
        webbrowser.open(url)
    # As Ctrl+C: a session ends its background commands so, and a review left open would send its comments
    # to nobody.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        desk.close()
    return 0
