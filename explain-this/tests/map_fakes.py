"""The map_shop fixture change (c1 → c2: coupon codes at checkout) and canned answers for the change map's
two stages, written against its real units. Every quote here appears exactly once in the text it cites."""

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from explain_this.adapters.code import CodeAdapter
from explain_this.changemap import Prepared, prepare
from explain_this.changemap.group import Grouped
from explain_this.changemap.prepare import AreaJob, area_jobs
from explain_this.cli import main
from explain_this.config import MapConfig
from explain_this.llm import Ask
from explain_this.paths import project_dir, store_path
from explain_this.pipeline.intake import change_line, scope_of
from explain_this.store.db import open_store
from tests import pipeline_fakes
from tests.model_fakes import CALL_USD, ScriptedAsker, answered_by
from tests.repo_builder import build_repo

CHECKOUT_AREA = "Take coupon codes at checkout"
REST_AREA = "Settings, documents and the lock file"
CHECKOUT = "shop/checkout.py::checkout@"
COUPONS = "shop/coupons.py::COUPONS@"
MAX_PERCENT = "shop/coupons.py::MAX_COUPON_PERCENT@"
COUPON_PERCENT = "shop/coupons.py::coupon_percent@"
COUPONS_FILE = "shop/coupons.py@"  # the file's changed lines outside any definition
SETTINGS = "settings.toml@"
README = "README.md@"
PLAN_PASSAGE = "doc:docs/plans/coupons.md:L7"
READS_ENV = 'coupon = os.environ.get("SHOP_COUPON")'
REFUSES = 'raise ValueError(f"unknown coupon {code!r}")'
CAPS = "return min(percent, MAX_COUPON_PERCENT)"
CAP_VALUE = "MAX_COUPON_PERCENT = 30.0"
CAP_COMMENT = "A typo in the table must not give the shop away"
COMMIT_REASON = "wants them to work the same day"
PLAN_REASON = "adding one is a one-line change a reviewer can read"
SESSION_WORDS = "We added coupons because marketing asked for codes it can hand out at events."
SESSION_REASON = "marketing asked for codes it can hand out"
CHECKOUT_FILES = [
    "shop/checkout.py",
    "shop/coupons.py",
    "shop/pricing.py",
    "tests/fixtures/carts/big.json",
    "tests/test_coupons.py",
]
REST_FILES = ["README.md", "docs/coupons.md", "settings.toml", "uv.lock"]


def map_shop(tmp_path: Path) -> tuple[Path, sqlite3.Connection]:
    """The fixture repo and its indexed store."""
    repo = build_repo("map_shop", tmp_path)
    conn = open_store(store_path(repo))
    CodeAdapter(repo).load(str(repo), conn)
    return repo, conn


def prepared(repo: Path, conn: sqlite3.Connection, session: str = "") -> Prepared:
    """Everything the map needs before its first call, for the fixture's last commit."""
    return prepare(conn, repo, None, MapConfig(), change_line(scope_of(repo, None)), session)


def jobs(p: Prepared) -> tuple[AreaJob, AreaJob]:
    """The checkout area and the rest, as `areas_json` sorts the fixture's files."""
    grouped = Grouped(
        "Add coupon codes to checkout", [(CHECKOUT_AREA, CHECKOUT_FILES), (REST_AREA, REST_FILES)]
    )
    checkout, rest = area_jobs(p, grouped)
    return checkout, rest


def key(conn: sqlite3.Connection, prefix: str) -> str:
    """The new-side unit whose key starts with `prefix`."""
    rows = conn.execute(
        "SELECT key, attrs FROM nodes WHERE key LIKE ? ORDER BY key", (prefix + "%",)
    ).fetchall()
    found = [str(r[0]) for r in rows if json.loads(r[1] or "{}").get("side") != "old"]
    assert found, prefix
    return found[0]


def cite(conn: sqlite3.Connection, prefix: str, quote: str) -> dict[str, str]:
    return {"unit_id": key(conn, prefix), "quote": quote}


def commit_id(conn: sqlite3.Connection) -> str:
    """`commit:<sha7>` of the fixture's head commit, read from a hunk's key."""
    sha = key(conn, COUPONS_FILE).split("@", 1)[1].split(":", 1)[0]
    return f"commit:{sha[:7]}"


def areas_json() -> str:
    return json.dumps(
        {
            "title": "Add coupon codes to checkout",
            "areas": [
                {"title": CHECKOUT_AREA, "files": ["shop/", "tests/"]},
                {"title": REST_AREA, "files": ["README.md", "docs/", "settings.toml", "uv.lock"]},
            ],
        }
    )


def _why(text: str, source: str, unit_id: str, quote: str) -> dict[str, object]:
    return {"text": text, "source": source, "citation": {"unit_id": unit_id, "quote": quote}}


def why_from(conn: sqlite3.Connection, source: str) -> dict[str, object]:
    """The reason for the checkout area as each kind of source states it."""
    if source == "commit":
        text = "Marketing hands out codes at events and wants them to work the same day."
        return _why(text, source, commit_id(conn), COMMIT_REASON)
    if source == "comment":
        text = "The cap is there so a typo in the table cannot give the shop away."
        return _why(text, source, key(conn, COUPONS_FILE), CAP_COMMENT)
    if source == "document":
        text = "The plan keeps every code in one table so adding one is easy to review."
        return _why(text, source, PLAN_PASSAGE, PLAN_REASON)
    if source == "session":
        return _why("Marketing asked for codes it can hand out at events.", source, "session", SESSION_REASON)
    return {"text": "Probably so the shop can run promotions.", "source": "guess"}


def checkout_area(conn: sqlite3.Connection, why: str = "commit") -> dict[str, Any]:
    return {
        "what": [
            {
                "text": "Checkout reads a coupon code from `SHOP_COUPON` and passes it to `apply_discount`.",
                "citations": [cite(conn, CHECKOUT, READS_ENV)],
            },
            {
                "text": "A code that is not in the table raises an error instead of being ignored.",
                "citations": [cite(conn, COUPON_PERCENT, REFUSES)],
            },
        ],
        "why": why_from(conn, why),
        "after": [
            {
                "text": "No coupon takes more than 30 percent off, even when the table says more.",
                "citations": [cite(conn, COUPON_PERCENT, CAPS)],
            }
        ],
        "edit": [
            {"label": "Largest percent a coupon may take", "citation": cite(conn, MAX_PERCENT, CAP_VALUE)},
            {"label": "The table of codes", "citation": cite(conn, COUPONS, 'COUPONS = {"WELCOME5": 5.0')},
        ],
    }


def rest_area(conn: sqlite3.Connection) -> dict[str, object]:
    return {
        "what": [
            {
                "text": "The settings file turns coupons on.",
                "citations": [cite(conn, SETTINGS, "coupons = true")],
            },
            {
                "text": "The README says how to set a coupon code.",
                "citations": [cite(conn, README, "checkout takes its percent off as well")],
            },
        ],
        "why": {"text": "Probably so the settings and the README match the new code.", "source": "guess"},
        "after": [],
        "edit": [{"label": "Whether coupons are on", "citation": cite(conn, SETTINGS, "coupons = true")}],
    }


def route(conn: sqlite3.Connection, why: str = "commit") -> Callable[[Ask], str]:
    """Answers both map stages for the map_shop change. Replies are built now, on this thread: SQLite
    connections can't be shared with the workflow's worker threads."""
    replies = {
        "areas": areas_json(),
        CHECKOUT_AREA: json.dumps(checkout_area(conn, why)),
        REST_AREA: json.dumps(rest_area(conn)),
    }

    def reply(ask: Ask) -> str:
        if ask.stage == "map_areas":
            return replies["areas"]
        return replies[CHECKOUT_AREA if f"Title: {CHECKOUT_AREA}" in ask.user else REST_AREA]

    return reply


def scripted(conn: sqlite3.Connection, why: str = "commit") -> ScriptedAsker:
    router = route(conn, why)
    return ScriptedAsker({"map_areas": [router], "map_area": [router]})


def py_shop_route(conn: sqlite3.Connection) -> Callable[[Ask], str]:
    """Everything `explain-this run` asks about the py_shop change: the map's two stages (one area holding
    its five files), then the lesson's stages as `pipeline_fakes.route` answers them."""
    lesson = pipeline_fakes.route(conn)
    files = ["docs/", "old_notes.py", "shop/", "tests/"]
    areas = json.dumps(
        {"title": "Cap discounts at checkout", "areas": [{"title": "Capped discounts", "files": files}]}
    )
    quote = pipeline_fakes.cite(conn, pipeline_fakes.CHECKOUT, pipeline_fakes.CALL_TOTAL)
    area = json.dumps(
        {
            "what": [{"text": "Checkout charges the discounted subtotal.", "citations": [quote]}],
            "why": {"text": "Probably so the shop can run sales.", "source": "guess"},
            "after": [],
            "edit": [],
        }
    )

    def reply(ask: Ask) -> str:
        if ask.stage == "map_areas":
            return areas
        return area if ask.stage == "map_area" else lesson(ask)

    return reply


# -- the command line -----------------------------------------------------------------------------------
# The call that sorts the files and the first area's use this up, so the second area's is refused.
TIGHT = f"[pipeline]\nmax_cost_usd = {2 * CALL_USD}\nconcurrency = 1\n"


def draw(repo: Path, router: Callable[[Ask], str], *args: str) -> tuple[int, list[str]]:
    """Run `explain-this map` into the folder `shop`, with `router` as the model. Returns the exit code and
    each request sent."""
    with answered_by(router) as asks:
        code = main(["map", "--repo", str(repo), "--no-open", "--map-slug", "shop", *args])
    return code, [ask.user for ask in asks]


def page_folder(repo: Path) -> Path:
    return project_dir(repo) / "lessons" / "shop"


def page_data(repo: Path) -> dict[str, Any]:
    return json.loads((page_folder(repo) / "work" / "map.json").read_text())


def settings(home: Path, text: str) -> None:
    """Write `text` as the settings file of the test's EXPLAIN_THIS_HOME."""
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(text)


def stopped(tmp_path: Path, home: Path) -> tuple[Path, sqlite3.Connection, int]:
    """The fixture change drawn under a limit its first area uses up."""
    settings(home, TIGHT)
    repo, conn = map_shop(tmp_path)
    code, _ = draw(repo, route(conn), "--yes")
    return repo, conn, code
