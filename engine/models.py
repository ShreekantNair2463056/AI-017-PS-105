"""Domain models and rate tables (BR-01, BR-12, BR-14, BR-22/23).

Entities are plain dataclasses. Money fields are Decimal (see money.py).
Rate tables live here so every rule module reads the same numbers.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from .money import to_decimal


class VehicleType(str, Enum):
    CAR = "CAR"
    BIKE = "BIKE"


class Segment(str, Enum):
    HATCHBACK = "HATCHBACK"
    SEDAN = "SEDAN"
    SUV = "SUV"
    LUXURY = "LUXURY"
    BIKE = "BIKE"


class BookingStatus(str, Enum):
    CONFIRMED = "CONFIRMED"
    ACTIVE = "ACTIVE"          # trip started
    CLOSED = "CLOSED"          # trip ended and billed
    CANCELLED = "CANCELLED"


class PricingMode(str, Enum):
    HOURLY = "HOURLY"
    DAILY = "DAILY"


# --- Rate tables -----------------------------------------------------------

MIN_AGE = {VehicleType.CAR: 21, VehicleType.BIKE: 18}                      # BR-01

DEPOSIT = {                                                                 # BR-14
    Segment.HATCHBACK: Decimal("3000"),
    Segment.SEDAN: Decimal("5000"),
    Segment.SUV: Decimal("8000"),
    Segment.LUXURY: Decimal("20000"),
    Segment.BIKE: Decimal("1000"),
}

EXCESS_KM_RATE = {                                                          # BR-12
    Segment.HATCHBACK: Decimal("8"),
    Segment.SEDAN: Decimal("12"),
    Segment.SUV: Decimal("12"),
    Segment.LUXURY: Decimal("20"),
    Segment.BIKE: Decimal("3"),
}

FUEL_RATE_PER_EIGHTH = {                                                    # BR-23
    VehicleType.CAR: Decimal("600"),
    VehicleType.BIKE: Decimal("150"),
}

KM_PER_HOUR = 15                                                            # BR-11
KM_PER_DAY = 300
WEEKEND_MULTIPLIER = Decimal("1.2")                                         # BR-07


# --- Entities --------------------------------------------------------------

@dataclass
class Host:
    host_id: str
    name: str = ""
    completed_trips: int = 0
    rank: int = 0                  # lowered on late host cancellation (BR-32)


@dataclass(frozen=True)
class Vehicle:
    vehicle_id: str
    host_id: str
    vtype: VehicleType
    segment: Segment
    hourly_rate: Decimal
    daily_rate: Decimal
    home_city: str = ""

    def __post_init__(self):
        object.__setattr__(self, "hourly_rate", to_decimal(self.hourly_rate))
        object.__setattr__(self, "daily_rate", to_decimal(self.daily_rate))
        if self.hourly_rate <= 0 or self.daily_rate <= 0:
            raise ValueError("rates must be positive")
        if (self.vtype is VehicleType.BIKE) != (self.segment is Segment.BIKE):
            raise ValueError("BIKE type must use BIKE segment, and vice versa")


@dataclass
class Guest:
    guest_id: str
    name: str
    age: int
    licence_valid_till: date       # last day the licence is valid (inclusive)
    trust_score: int
    open_claim: Decimal = Decimal("0")   # unpaid damage claim; > 0 blocks booking (BR-04, BR-18)

    def has_open_claim(self) -> bool:
        return self.open_claim > 0


@dataclass
class DamageItem:
    item: str
    amount: Decimal                # assessed from rate card (BR-26)
    photo: bool = False
    reported_at: datetime | None = None

    def __post_init__(self):
        self.amount = to_decimal(self.amount)


@dataclass
class Booking:
    booking_id: str
    guest_id: str
    vehicle_id: str
    start: datetime
    end: datetime
    protection: bool = False
    status: BookingStatus = BookingStatus.CONFIRMED
    mode: PricingMode | None = None
    deposit_blocked: Decimal = Decimal("0")

    def __post_init__(self):
        if self.end <= self.start:
            raise ValueError("booking end must be after start")


@dataclass
class TripReport:
    booking_id: str
    start_odometer: int
    end_odometer: int
    start_fuel: int                # eighths of a tank, 0..8
    end_fuel: int
    actual_return: datetime
    damages: list[DamageItem] = field(default_factory=list)

    def __post_init__(self):
        if self.end_odometer < self.start_odometer:
            raise ValueError("end odometer cannot be below start odometer")
        for lvl in (self.start_fuel, self.end_fuel):
            if not 0 <= lvl <= 8:
                raise ValueError("fuel level must be 0..8 eighths")

    @property
    def km_driven(self) -> int:
        return self.end_odometer - self.start_odometer