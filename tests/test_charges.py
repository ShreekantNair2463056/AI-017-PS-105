from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from engine.charges import (
    assessed_damage, compute_trip_charges, damage_liability, excess_km_charge,
    fuel_charge, late_charges, protection_fee,
)
from engine.models import Booking, DamageItem, Segment, TripReport, Vehicle, VehicleType
from engine.pricing import quote_trip

D = datetime
END = D(2026, 12, 21, 13, 0)


def car(segment=Segment.SEDAN, hourly=100):
    return Vehicle("V1", "H1", VehicleType.CAR, segment, hourly, 5000)


def bike():
    return Vehicle("V2", "H1", VehicleType.BIKE, Segment.BIKE, 40, 300)


def mins(m):
    return END + timedelta(minutes=m)


# ---- excess km ----

@pytest.mark.parametrize("segment,rate", [
    (Segment.HATCHBACK, 8), (Segment.SEDAN, 12), (Segment.SUV, 12), (Segment.LUXURY, 20),
])
def test_excess_km_rates(segment, rate):
    assert excess_km_charge(car(segment), 350, 300) == Decimal(50 * rate)


def test_excess_km_bike_rate():
    assert excess_km_charge(bike(), 110, 100) == Decimal("30.00")


def test_no_excess_within_allowance():
    assert excess_km_charge(car(), 300, 300) == Decimal("0.00")
    assert excess_km_charge(car(), 100, 300) == Decimal("0.00")


# ---- late ----

def test_exactly_30_min_late_is_free():              # edge case, A-5
    assert late_charges(car(), END, mins(30)).total == Decimal("0.00")


def test_on_time_and_early_are_free():
    assert late_charges(car(), END, END).total == 0
    assert late_charges(car(), END, mins(-90)).total == 0


def test_31_min_late_is_one_started_hour_at_1_5x():
    lc = late_charges(car(), END, mins(31))
    assert lc.started_hours == 1 and lc.charge == Decimal("150.00")


def test_exactly_one_hour_late_is_one_started_hour():
    assert late_charges(car(), END, mins(60)).started_hours == 1


def test_61_min_late_is_two_started_hours():
    assert late_charges(car(), END, mins(61)).charge == Decimal("300.00")


def test_three_hours_late_all_tier1():
    assert late_charges(car(), END, mins(180)).charge == Decimal("450.00")


def test_beyond_three_hours_switches_to_2x():
    lc = late_charges(car(), END, mins(181))         # 4 started hours: 3x1.5 + 1x2
    assert lc.started_hours == 4 and lc.charge == Decimal("650.00")


def test_exactly_six_hours_no_inconvenience_fee():   # A-6
    lc = late_charges(car(), END, mins(360))
    assert lc.charge == Decimal("1050.00") and lc.inconvenience_fee == 0


def test_beyond_six_hours_adds_inconvenience_fee():
    lc = late_charges(car(), END, mins(361))         # 7 started hours: 4.5 + 4x2 = 12.5x
    assert lc.charge == Decimal("1250.00")
    assert lc.inconvenience_fee == Decimal("1000.00")
    assert lc.total == Decimal("2250.00")


# ---- fuel ----

def test_bike_fuel_3_of_8_from_4_of_8():             # edge case
    assert fuel_charge(bike(), 4, 3) == Decimal("150.00")


def test_car_fuel_shortfall():
    assert fuel_charge(car(), 4, 1) == Decimal("1800.00")


def test_fuel_surplus_not_refunded():
    assert fuel_charge(car(), 4, 6) == Decimal("0.00")
    assert fuel_charge(car(), 4, 4) == Decimal("0.00")


# ---- damage ----

def test_damage_requires_photo():
    items = [DamageItem("dent", 800, photo=True), DamageItem("scratch", 500, photo=False)]
    assert assessed_damage(items, END) == Decimal("800.00")


def test_damage_24h_window_boundary():               # A-7
    ok = DamageItem("a", 100, True, END + timedelta(hours=24))
    late = DamageItem("b", 200, True, END + timedelta(hours=24, minutes=1))
    assert assessed_damage([ok, late], END) == Decimal("100.00")


def test_damage_without_report_time_counts():        # A-18
    assert assessed_damage([DamageItem("a", 300, True)], END) == Decimal("300.00")


def test_protected_liability_capped_at_1500():
    assert damage_liability(Decimal("1500"), True, Decimal("2500")) == Decimal("1500.00")  # edge case
    assert damage_liability(Decimal("4000"), True, Decimal("5000")) == Decimal("1500.00")
    assert damage_liability(Decimal("900"), True, Decimal("5000")) == Decimal("900.00")


def test_protected_cap_can_exceed_a_halved_deposit():  # bike, trust >= 80 -> deposit 500
    assert damage_liability(Decimal("1500"), True, Decimal("500")) == Decimal("1500.00")


def test_unprotected_liability_capped_at_deposit():  # A-8
    assert damage_liability(Decimal("4000"), False, Decimal("3000")) == Decimal("3000.00")
    assert damage_liability(Decimal("2000"), False, Decimal("3000")) == Decimal("2000.00")


# ---- protection fee ----

@pytest.mark.parametrize("price,fee", [
    ("1000", "150.00"),    # 8% = 80 -> min 150
    ("1875", "150.00"),    # 8% = 150 exactly
    ("3000", "240.00"),
])
def test_protection_fee(price, fee):
    assert protection_fee(Decimal(price)) == Decimal(fee)


# ---- aggregate ----

def test_compute_trip_charges_end_to_end():
    v = car()
    start = D(2026, 12, 21, 10, 0)                  # Monday, weekday pricing
    booking = Booking("B1", "G1", "V1", start, END, protection=False)
    quote = quote_trip(v, start, END)               # 3h -> 45 km allowance
    report = TripReport(
        "B1", 1000, 1060, 4, 2, mins(40),
        [DamageItem("dent", 800, photo=True)],
    )
    c = compute_trip_charges(v, booking, quote, report, Decimal("5000"))
    assert c.excess_km == Decimal("180.00")          # 15 km x 12
    assert c.late.total == Decimal("150.00")         # 40 min -> 1 started hour x 1.5 x 100
    assert c.fuel == Decimal("1200.00")              # 2 eighths x 600
    assert c.damage_assessed == Decimal("800.00")
    assert c.damage_liability == Decimal("800.00")
    assert c.late_total == c.late.total