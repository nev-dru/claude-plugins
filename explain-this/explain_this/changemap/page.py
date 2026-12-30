"""Write a change map as a folder the browser opens from disk or from `explain-this serve`: the page, its
script and styles, and the map's data as a script file (the page allows no inline script)."""

import json
import shutil
from pathlib import Path

from explain_this.build_lesson import PLAYER_DIR, slugify
from explain_this.changemap.lessons import Shelf
from explain_this.changemap.model import ChangeMap
from explain_this.paths import project_dir

# (file in player/, its name in the built folder)
MAP_FILES = (
    ("map.html", "index.html"),
    ("player.css", "player.css"),
    ("map.css", "map.css"),
    ("maplinks.js", "maplinks.js"),
    ("mapdesk.js", "mapdesk.js"),
    ("map.js", "map.js"),
)
DATA_FILE = "map-data.js"


def _write_player(shelf: Shelf, slug: str) -> None:
    for source, name in MAP_FILES:
        shutil.copyfile(PLAYER_DIR / source, shelf.root / slug / name)
    shelf.write_marks(slug)


def refresh_pages(repo: Path) -> None:
    """Give every map of this project the page of this version. A page is copied when its map is drawn, so an
    older one lacks what the server can do for it by now."""
    shelf = Shelf.of(repo)
    for kept in shelf.root.glob("*/work/map.json"):
        _write_player(shelf, kept.parents[1].name)


def build_page(repo: Path, slug: str, cmap: ChangeMap) -> Path:
    out = project_dir(repo) / "lessons" / slugify(slug)
    (out / "work").mkdir(parents=True, exist_ok=True)
    data = cmap.model_dump(mode="json")
    (out / DATA_FILE).write_text("window.EXPLAIN_MAP = " + json.dumps(data) + ";\n", encoding="utf-8")
    (out / "work" / "map.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    _write_player(Shelf.of(repo), out.name)
    return out
