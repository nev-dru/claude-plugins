"""Season passes. Every amount is a whole number of cents."""

from saltmarsh.fares import crossing_fare

PASS_CROSSINGS = {"week": 10, "month": 36}
PASS_PERCENT = {"week": 90, "month": 80}


def pass_price(kind, distance_km):
    """The price in cents of a pass: its crossings at the pass's share of the single fare."""
    single = crossing_fare(distance_km)
    return single * PASS_CROSSINGS[kind] * PASS_PERCENT[kind] // 100


def refund(kind, distance_km, crossings_used):
    """The refund in cents for the crossings of a pass not yet used."""
    left = max(PASS_CROSSINGS[kind] - crossings_used, 0)
    return pass_price(kind, distance_km) * left // PASS_CROSSINGS[kind]
