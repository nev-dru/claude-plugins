"""Which item lies behind which door."""
from datetime import datetime, timedelta

from . import codes, events

STATUSES = ("placed", "ready", "collected", "returned_to_shelf")


def place(store, reservation, door, now: datetime) -> dict:
    """POST /holds: staff put a reserved item into a locker."""
    hold = {"reservation": reservation, "door": door, "status": "ready", "placed": now, "code": codes.new()}
    store.save("holds", hold)
    events.send("hold.ready", reservation=reservation, door=door)
    return hold


def collect(store, code: str, now: datetime) -> dict:
    """POST /doors/open: the door screen sends the code a borrower typed."""
    hold = store.find("holds", code=code, status="ready")
    if hold is None or codes.expired(hold, now):
        raise PermissionError("code not accepted")
    hold.update(status="collected", collected=now)
    store.save("holds", hold)
    events.send("hold.collected", reservation=hold["reservation"], door=hold["door"])
    return hold


def overdue(store, now: datetime, days: int = 5) -> list:
    """GET /holds/overdue: items the desk takes out again."""
    return [h for h in store.all("holds", status="ready") if now - h["placed"] > timedelta(days=days)]
