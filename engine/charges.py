"""Trip-close charges: excess km, late, fuel, damage, protection fee.

Rules implemented: BR-12, BR-13, BR-19 to BR-29.
Assumptions: A-5 (30 min grace inclusive), A-6 (late fee only if strictly > 6h),
A-7 (24h damage window inclusive), A-8 (no protection -> liability capped at deposit),
A-12 (round per line item), A-14 (late rate = base hourly rate),
A-16 (late hours counted from the scheduled end, grace is only a threshold),
A-17 (inconvenience fee belongs to the "late fee" bucket in the deduction order),
A-18 (damage item with no report time is treated as reported in time),
A-19 (protection fee is computed on the duration charge known at booking).
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from .models import (
    EXCESS_KM_RATE,
    FUEL_RATE_PER_EIGHTH,
    Booking,
    DamageItem,
    TripReport,
    Vehicle,
)
from .money import ZERO, money
from .pricing import PriceQuote

GRACE = timedelta(minutes=30)
LATE_TIER1_HOURS = 3
LATE_TIER1_MULT = Decimal("1.5")
LATE_TIER2_MULT = Decimal(2)
INCONVENIENCE_AFTER = timedelta(hours=6)
INCONVENIENCE_FEE = Decimal(1000)
DAMAGE_WINDOW = timedelta(hours=24)
PROTECTION_CAP = Decimal(1500)
PROTECTION_RATE = Decimal("0.08")
PROTECTION_MIN = Decimal(150)


# --- Excess km (BR-12, BR-13) ---------------------------------------------

def excess_km_charge(vehicle: Vehicle, km_driven: int, allowance_km: int) -> Decimal:
    excess = max(0, km_driven - allowance_km)
    return money(Decimal(excess) * EXCESS_KM_RATE[vehicle.segment])


# --- Late return (BR-19 to BR-21) -----------------------------------------

@dataclass(frozen=True)
class LateCharges:
    started_hours: int
    charge: Decimal            # 1.5x / 2x tiers
    inconvenience_fee: Decimal # Rs 1,000 if late beyond 6h

    @property
    def total(self) -> Decimal:
        return self.charge + self.inconvenience_fee


def late_charges(vehicle: Vehicle, scheduled_end: datetime, actual_return: datetime) -> LateCharges:
    late = actual_return - scheduled_end
    if late <= GRACE:                                   # BR-19, A-5
        return LateCharges(0, ZERO, ZERO)

    secs = int(late.total_seconds())
    hours = -(-secs // 3600)                            # started hours, A-16
    tier1 = min(hours, LATE_TIER1_HOURS)
    tier2 = hours - tier1
    multiplier_sum = tier1 * LATE_TIER1_MULT + tier2 * LATE_TIER2_MULT   # BR-20
    charge = money(vehicle.hourly_rate * multiplier_sum)                  # A-14
    fee = money(INCONVENIENCE_FEE) if late > INCONVENIENCE_AFTER else ZERO  # BR-21, A-6
    return LateCharges(hours, charge, fee)


# --- Fuel (BR-22 to BR-24) -------------------------------------------------

def fuel_charge(vehicle: Vehicle, start_fuel: int, end_fuel: int) -> Decimal:
    short = max(0, start_fuel - end_fuel)               # surplus ignored, BR-24
    return money(Decimal(short) * FUEL_RATE_PER_EIGHTH[vehicle.vtype])


# --- Damage and protection (BR-25 to BR-29) -------------------------------

def assessed_damage(items: Iterable[DamageItem], trip_end: datetime) -> Decimal:
    """Sum of items reported with a photo within 24h of trip end (BR-25, A-7, A-18)."""
    total = Decimal(0)
    for it in items:
        if not it.photo:
            continue
        if it.reported_at is not None and it.reported_at - trip_end > DAMAGE_WINDOW:
            continue
        total += it.amount
    return money(total)


def damage_liability(assessed: Decimal, protected: bool, deposit: Decimal) -> Decimal:
    """Guest's share of assessed damage. Protected: capped at Rs 1,500 per trip (BR-29).
    Not protected: capped at the deposit (BR-28, A-8)."""
    cap = PROTECTION_CAP if protected else deposit
    return money(min(assessed, cap))


def protection_fee(trip_price: Decimal) -> Decimal:
    """8% of trip price, minimum Rs 150 (BR-27)."""
    return money(max(trip_price * PROTECTION_RATE, PROTECTION_MIN))


# --- Aggregate -------------------------------------------------------------

@dataclass(frozen=True)
class ChargeBreakdown:
    excess_km: Decimal
    late: LateCharges
    fuel: Decimal
    damage_assessed: Decimal
    damage_liability: Decimal

    @property
    def late_total(self) -> Decimal:
        return self.late.total


def compute_trip_charges(vehicle: Vehicle, booking: Booking, quote: PriceQuote,
                         report: TripReport, deposit: Decimal) -> ChargeBreakdown:
    """All close-of-trip charges, before the deposit deduction and commission split (BR-P2)."""
    assessed = assessed_damage(report.damages, report.actual_return)
    return ChargeBreakdown(
        excess_km=excess_km_charge(vehicle, report.km_driven, quote.allowance_km),
        late=late_charges(vehicle, booking.end, report.actual_return),
        fuel=fuel_charge(vehicle, report.start_fuel, report.end_fuel),
        damage_assessed=assessed,
        damage_liability=damage_liability(assessed, booking.protection, deposit),
    )