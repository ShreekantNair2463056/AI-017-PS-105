"""Guest eligibility checks (BR-01 to BR-04).

All checks run and every failure is reported, in the spec's order:
age -> licence -> trust vs luxury -> open claim.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .models import MIN_AGE, Guest, Segment, Vehicle

AGE = "AGE"
LICENCE = "LICENCE"
TRUST = "TRUST"
OPEN_CLAIM = "OPEN_CLAIM"

LUXURY_MIN_TRUST = 40


@dataclass(frozen=True)
class EligibilityResult:
    reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return not self.reasons

    @property
    def first_reason(self) -> str | None:
        return self.reasons[0] if self.reasons else None


def age_ok(guest: Guest, vehicle: Vehicle) -> bool:
    """BR-01: >= 21 for cars, >= 18 for bikes."""
    return guest.age >= MIN_AGE[vehicle.vtype]


def licence_ok(guest: Guest, trip_end: datetime) -> bool:
    """BR-02: licence valid through trip end + 1 day.
    A licence expiring on the trip end date therefore fails."""
    return guest.licence_valid_till >= (trip_end.date() + timedelta(days=1))


def trust_ok(guest: Guest, vehicle: Vehicle) -> bool:
    """BR-03: trust < 40 cannot book the luxury segment (exactly 40 passes)."""
    return not (vehicle.segment is Segment.LUXURY and guest.trust_score < LUXURY_MIN_TRUST)


def claim_ok(guest: Guest) -> bool:
    """BR-04: an open unpaid damage claim blocks booking."""
    return not guest.has_open_claim()


def check_eligibility(guest: Guest, vehicle: Vehicle, trip_end: datetime) -> EligibilityResult:
    reasons = []
    if not age_ok(guest, vehicle):
        reasons.append(AGE)
    if not licence_ok(guest, trip_end):
        reasons.append(LICENCE)
    if not trust_ok(guest, vehicle):
        reasons.append(TRUST)
    if not claim_ok(guest):
        reasons.append(OPEN_CLAIM)
    return EligibilityResult(tuple(reasons))