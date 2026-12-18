from datetime import date, datetime
from decimal import Decimal

import pytest

from engine.models import (
    DEPOSIT,
    EXCESS_KM_RATE,
    FUEL_RATE_PER_EIGHTH,
    MIN_AGE,
    Booking,
    DamageItem,
    Guest,
    Segment,
    TripReport,
    Vehicle,
    VehicleType,
)

D = datetime


def test_deposit_table():  # BR-14
    assert DEPOSIT[Segment.HATCHBACK] == 3000
    assert DEPOSIT[Segment.SEDAN] == 5000
    assert DEPOSIT[Segment.SUV] == 8000
    assert DEPOSIT[Segment.LUXURY] == 20000
    assert DEPOSIT[Segment.BIKE] == 1000


def test_excess_km_table():  # BR-12
    assert EXCESS_KM_RATE[Segment.HATCHBACK] == 8
    assert EXCESS_KM_RATE[Segment.SEDAN] == EXCESS_KM_RATE[Segment.SUV] == 12
    assert EXCESS_KM_RATE[Segment.LUXURY] == 20
    assert EXCESS_KM_RATE[Segment.BIKE] == 3


def test_fuel_and_age_tables():  # BR-23, BR-01
    assert FUEL_RATE_PER_EIGHTH[VehicleType.CAR] == 600
    assert FUEL_RATE_PER_EIGHTH[VehicleType.BIKE] == 150
    assert MIN_AGE[VehicleType.CAR] == 21 and MIN_AGE[VehicleType.BIKE] == 18


def test_vehicle_rates_become_decimal():
    v = Vehicle("V1", "H1", VehicleType.CAR, Segment.SEDAN, "200", 1500)
    assert v.hourly_rate == Decimal(200) and v.daily_rate == Decimal(1500)


def test_vehicle_rejects_float_rate():
    with pytest.raises(TypeError):
        Vehicle("V1", "H1", VehicleType.CAR, Segment.SEDAN, 200.5, 1500)


def test_vehicle_rejects_mismatched_type_segment():
    with pytest.raises(ValueError):
        Vehicle("V1", "H1", VehicleType.BIKE, Segment.SEDAN, 50, 400)
    with pytest.raises(ValueError):
        Vehicle("V1", "H1", VehicleType.CAR, Segment.BIKE, 50, 400)


def test_booking_requires_positive_duration():
    with pytest.raises(ValueError):
        Booking("B1", "G1", "V1", D(2026, 12, 20, 10), D(2026, 12, 20, 10))


def test_trip_report_validation():
    t = D(2026, 12, 20, 10)
    with pytest.raises(ValueError):
        TripReport("B1", 100, 90, 4, 4, t)
    with pytest.raises(ValueError):
        TripReport("B1", 100, 150, 4, 9, t)
    assert TripReport("B1", 100, 150, 4, 3, t).km_driven == 50


def test_guest_open_claim_flag():
    g = Guest("G1", "A", 25, date(2027, 1, 1), 70)
    assert not g.has_open_claim()
    g.open_claim = Decimal(500)
    assert g.has_open_claim()


def test_damage_amount_decimal():
    assert DamageItem("dent", "1500").amount == Decimal(1500)