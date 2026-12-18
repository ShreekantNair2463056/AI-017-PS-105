from datetime import datetime
from decimal import Decimal

from engine.models import PricingMode, Segment, Vehicle, VehicleType
from engine.pricing import choose_mode, extension_charge, quote_trip

D = datetime


def car(hourly, daily):
    return Vehicle("V1", "H1", VehicleType.CAR, Segment.SEDAN, hourly, daily)


# Mon-Tue 2026-12-21/22 are weekdays outside the weekend window.
MON = D(2026, 12, 21, 10, 0)


def test_short_weekday_trip_hourly():
    q = quote_trip(car(100, 2000), MON, D(2026, 12, 21, 13, 0))
    assert q.mode is PricingMode.HOURLY
    assert q.duration_charge == Decimal("300.00")
    assert q.allowance_km == 45                      # 15 km x 3 h


def test_daily_cheaper_under_24h():
    q = quote_trip(car(100, 800), MON, D(2026, 12, 21, 20, 0))   # 10h = 1000 vs 800
    assert q.mode is PricingMode.DAILY
    assert q.duration_charge == Decimal("800.00")
    assert q.allowance_km == 300


def test_exactly_24h_tie_goes_hourly():              # edge case: A-3
    q = quote_trip(car(50, 1200), MON, D(2026, 12, 22, 10, 0))   # 24 x 50 = 1200
    assert q.hourly_cost == q.daily_cost == Decimal("1200.00")
    assert q.mode is PricingMode.HOURLY
    assert q.allowance_km == 360


def test_exactly_24h_daily_cheaper():
    q = quote_trip(car(60, 1200), MON, D(2026, 12, 22, 10, 0))   # 1440 vs 1200
    assert q.mode is PricingMode.DAILY and q.allowance_km == 300


def test_over_24h_forces_daily_even_if_hourly_cheaper():  # BR-09
    q = quote_trip(car(10, 1000), MON, D(2026, 12, 22, 11, 0))   # 25h: hourly 250
    assert q.hourly_cost == Decimal("250.00")
    assert q.mode is PricingMode.DAILY
    assert q.billed_days == 2 and q.duration_charge == Decimal("2000.00")
    assert q.allowance_km == 600


def test_friday_1730_start_only_post_1800_hours_weekend():   # edge case
    start = D(2026, 12, 18, 17, 30)                  # Friday
    q = quote_trip(car(100, 5000), start, D(2026, 12, 18, 20, 30))
    assert q.weekend_hours == 2
    assert q.duration_charge == Decimal("340.00")    # 100 + 2 x 120


def test_weekend_multiplier_rounding_half_up():
    q = quote_trip(car("10.03", 5000), D(2026, 12, 19, 10, 0), D(2026, 12, 19, 11, 0))
    assert q.duration_charge == Decimal("12.04")     # 12.036 -> 12.04


def test_weekend_multiplier_not_applied_in_daily_mode():     # A-4
    q = quote_trip(car(1000, 500), D(2026, 12, 19, 10, 0), D(2026, 12, 20, 12, 0))
    assert q.mode is PricingMode.DAILY
    assert q.duration_charge == Decimal("1000.00")   # 2 days x 500, flat


def test_choose_mode_unit():
    assert choose_mode(True, Decimal("1"), Decimal("999")) is PricingMode.DAILY
    assert choose_mode(False, Decimal("5"), Decimal("4")) is PricingMode.DAILY
    assert choose_mode(False, Decimal("4"), Decimal("4")) is PricingMode.HOURLY


def test_extension_weekday():
    assert extension_charge(car(100, 2000), MON, D(2026, 12, 21, 12, 0)) == Decimal("200.00")


def test_extension_crossing_friday_1800():           # A-15
    old_end = D(2026, 12, 18, 17, 0)
    assert extension_charge(car(100, 2000), old_end, D(2026, 12, 18, 19, 0)) == Decimal("220.00")