"""Notices shown to passengers, in their language."""

import json
from pathlib import Path

CATALOGS = Path(__file__).parent / "messages"


def catalog(language):
    """The notices of one language, by key."""
    return json.loads((CATALOGS / f"{language}.json").read_text(encoding="utf-8"))


def notice(key, language="en", **values):
    """One notice with its values filled in."""
    return catalog(language)[key].format(**values)
