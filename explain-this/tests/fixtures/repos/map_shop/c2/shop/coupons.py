"""Coupon codes and what each takes off."""

COUPONS = {"WELCOME5": 5.0, "SPRING10": 10.0, "TEAM40": 40.0}

# A typo in the table must not give the shop away, so no code takes more than this.
MAX_COUPON_PERCENT = 30.0


def coupon_percent(code: str | None) -> float:
    if code is None:
        return 0.0
    percent = COUPONS.get(code.strip().upper())
    if percent is None:
        raise ValueError(f"unknown coupon {code!r}")
    return min(percent, MAX_COUPON_PERCENT)
