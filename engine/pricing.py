"""Trip pricing: hourly vs daily mode, weekend multiplier, km allowance.

Rules implemented: BR-06 to BR-11 and BR-37.
Assumptions: A-2 (hour classified by start time), A-3 (tie -> hourly),
A-4 (weekend multiplier only in hourly mode), A-12 (round once per line item),
A-15 (extension hours get the weekend multiplier by their own clock time).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .models import KM_PER_DAY, KM_PER_HOUR, WEEKEND_MULTIPLIER, PricingMode, Vehicle
from .money import money
from .timeutil import DAY, HOUR, billed_days, billed_hours, is_weekend


@dataclass(frozen=True)
class PriceQuote:
    mode: PricingMode
    billed_hours: int
    billed_days: int
    weekend_hours: int         # weekend hours inside the hourly calculation
    hourly_cost: Decimal       # cost if priced hourly (shown even when daily wins)
    daily_cost: Decimal        # cost if priced daily
    duration_charge: Decimal   # the amount actually charged (chosen mode)
    allowance_km: int          # km allowance for the chosen mode


def hourly_cost(vehicle: Vehicle, start: datetime, hours: int) -> tuple[Decimal, int]:
    """Sum hourly rate over each billed hour; weekend hours x1.2 (BR-07, A-2).
    Returns (rounded cost, weekend hour count)."""
    total = Decimal("0")
    weekend = 0
    for i in range(hours):
        if is_weekend(start + i * HOUR):
            total += vehicle.hourly_rate * WEEKEND_MULTIPLIER
            weekend += 1
        else:
            total += vehicle.hourly_rate
    return money(total), weekend


def daily_cost(vehicle: Vehicle, days: int) -> Decimal:
    """Flat daily rate x billed days (BR-08, A-4)."""
    return money(vehicle.daily_rate * days)


def choose_mode(duration_over_24h: bool, hourly: Decimal, daily: Decimal) -> PricingMode:
    """BR-09: over 24h -> daily is mandatory; otherwise the cheaper one.
    Exact tie -> hourly (A-3)."""
    if duration_over_24h:
        return PricingMode.DAILY
    return PricingMode.DAILY if daily < hourly else PricingMode.HOURLY


def quote_trip(vehicle: Vehicle, start: datetime, end: datetime) -> PriceQuote:
    """Price a trip. Eligibility and availability are checked before this (BR-P1)."""
    hours = billed_hours(start, end)
    days = billed_days(start, end)
    h_cost, weekend = hourly_cost(vehicle, start, hours)
    d_cost = daily_cost(vehicle, days)

    mode = choose_mode((end - start) > DAY, h_cost, d_cost)
    if mode is PricingMode.HOURLY:
        charge, allowance = h_cost, KM_PER_HOUR * hours      # BR-11
    else:
        charge, allowance = d_cost, KM_PER_DAY * days

    return PriceQuote(mode, hours, days, weekend, h_cost, d_cost, charge, allowance)


def extension_charge(vehicle: Vehicle, old_end: datetime, new_end: datetime) -> Decimal:
    """BR-37: extension hours at the hourly rate. Already-elapsed hours are not
    repriced; only the new hours are classified for the weekend multiplier (A-15)."""
    hours = billed_hours(old_end, new_end)
    cost, _ = hourly_cost(vehicle, old_end, hours)
    return cost