"""Crossings and the timetable they form."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Crossing:
    route: str
    departs: int  # minutes after midnight
    minutes: int

    @property
    def arrives(self) -> int:
        return self.departs + self.minutes


def next_crossing(crossings, route, now):
    """The first crossing of a route that departs at or after now, or None."""
    later = [c for c in crossings if c.route == route and c.departs >= now]
    return min(later, key=lambda c: c.departs) if later else None


def clock(minutes):
    """Minutes after midnight as HH:MM."""
    return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"


def day_plan(crossings, route):
    """One line per crossing of a route, earliest first."""
    own = sorted((c for c in crossings if c.route == route), key=lambda c: c.departs)
    return [f"{clock(c.departs)} to {clock(c.arrives)}" for c in own]
