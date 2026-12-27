"""Pickup codes."""
import secrets
from datetime import datetime, timedelta

DIGITS = 6
VALID_AFTER_COLLECTION = timedelta(hours=1)


def new() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(DIGITS))


def expired(hold: dict, now: datetime) -> bool:
    return hold["status"] == "collected" and now - hold["collected"] > VALID_AFTER_COLLECTION
