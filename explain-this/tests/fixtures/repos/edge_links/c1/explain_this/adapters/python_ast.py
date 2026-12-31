"""Tier-1 extras for Python (imports, inheritance)."""

import sqlite3


def add_edges(store: sqlite3.Connection, sources: dict[str, str]) -> None:
    del store, sources
