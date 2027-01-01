"""Fares for a single crossing. Every amount is a whole number of cents."""

BASE_CENTS = 350
CENTS_PER_KM = 45
CHILD_PERCENT = 50


def crossing_fare(distance_km, passengers=1, children=0):
    """The fare in cents for one crossing: adults pay in full, children a share."""
    adult = BASE_CENTS + CENTS_PER_KM * distance_km
    child = adult * CHILD_PERCENT // 100
    return adult * passengers + child * children


def vehicle_fare(distance_km, length_m):
    """The fare in cents for a vehicle, by its length in whole metres."""
    return (BASE_CENTS + CENTS_PER_KM * distance_km) * max(length_m, 3)


def format_cents(cents):
    """Cents as a price, such as 12.05."""
    return f"{cents // 100}.{cents % 100:02d}"
