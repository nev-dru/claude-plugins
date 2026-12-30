"""Sorting a change's files into areas (stage `map_areas`). Intent: the map
"puts every changed file in exactly one area or in a named list of files not read", and the model is sent
summaries, not whole files."""

import json
from pathlib import Path

from explain_this.changemap.group import OTHER, group_files
from explain_this.config import PipelineConfig
from explain_this.llm import Caller
from explain_this.paths import store_path
from tests.map_fakes import (
    CAP_VALUE,
    CHECKOUT_AREA,
    CHECKOUT_FILES,
    REST_AREA,
    REST_FILES,
    areas_json,
    map_shop,
    prepared,
)
from tests.model_fakes import ScriptedAsker

READ = sorted([*CHECKOUT_FILES, *REST_FILES])  # every changed file but the secret-like `.env`


def test_folders_and_names_from_the_model_put_each_file_in_one_area(tmp_path: Path) -> None:
    repo, conn = map_shop(tmp_path)
    p = prepared(repo, conn)
    asker = ScriptedAsker({"map_areas": [areas_json()]})
    grouped = group_files(Caller(asker, store_path(repo), PipelineConfig()), p.group_request, READ, p.limit)
    assert grouped.title == "Add coupon codes to checkout"
    assert grouped.areas == [(CHECKOUT_AREA, CHECKOUT_FILES), (REST_AREA, REST_FILES)]
    assert asker.count("map_areas") == 1


def test_a_file_left_out_or_named_twice_is_asked_about_once_then_placed_by_code(tmp_path: Path) -> None:
    """The model may leave a file out, name one in two areas, or name a file the change does not touch.
    It is told once; whatever it answers then, each file still ends up in exactly one area."""
    repo, conn = map_shop(tmp_path)
    p = prepared(repo, conn)
    careless = json.dumps(
        {
            "title": "Add coupon codes to checkout",
            "areas": [
                {"title": CHECKOUT_AREA, "files": ["shop/", "tests/test_coupons.py", "README.md"]},
                {"title": REST_AREA, "files": ["README.md", "shop/coupons.py", "shop/orders.py"]},
            ],
        }
    )
    asker = ScriptedAsker({"map_areas": [careless, careless]})
    grouped = group_files(Caller(asker, store_path(repo), PipelineConfig()), p.group_request, READ, p.limit)
    second = asker.asks[1].user
    assert "4 changed file(s) are in no area: docs/coupons.md, settings.toml" in second
    assert "not changed files, so they cannot be in an area: shop/orders.py" in second
    assert "named in more than one area; keep each in one: README.md" in second
    assert asker.count("map_areas") == 2
    assert grouped.areas == [
        (CHECKOUT_AREA, ["README.md", "shop/checkout.py", "shop/pricing.py", "tests/test_coupons.py"]),
        (REST_AREA, ["shop/coupons.py"]),
        (OTHER, ["docs/coupons.md", "settings.toml", "tests/fixtures/carts/big.json", "uv.lock"]),
    ]
    assert sorted(path for _, paths in grouped.areas for path in paths) == READ


def test_the_sorting_call_sees_names_and_sizes_but_no_file_contents(tmp_path: Path) -> None:
    """Keeps cost down, and keeps a secret-like file's name and contents away from the model."""
    repo, conn = map_shop(tmp_path)
    request = prepared(repo, conn).group_request
    assert (
        "- shop/coupons.py  (code, added, +15 -0)  defines: COUPONS, MAX_COUPON_PERCENT, coupon_percent"
        in (request)
    )
    assert "- uv.lock  (config, changed, +2 -2)" in request
    assert CAP_VALUE not in request  # a line of shop/coupons.py
    assert "8.3.4" not in request  # the lock file's new pytest version
    assert ".env" not in request and "WELCOME5" not in request
