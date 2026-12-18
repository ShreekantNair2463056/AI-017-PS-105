from datetime import date, datetime
from decimal import Decimal

import pytest

from engine.eligibility import (
    AGE,
    LICENCE,
    OPEN_CLAIM,
    TRUST,
    check_eligibility,
)
from engine.models import Guest, Segment, Vehicle, VehicleType

D = datetime
END = D(2026, 12, 25, 18, 0)


def car(segment=Segment.SEDAN):
    return Vehicle("V1", "H1", VehicleType.CAR, segment, 100, 1000)


def bike():
    return Vehicle("V2", "H1", VehicleType.BIKE, Segment.BIKE, 40, 300)


def guest(**kw):
    base = dict(guest_id="G1", name="A", age=30, licence_valid_till=date(2027, 6, 1), trust_score=70)
    base.update(kw)
    return Guest(**base)


def test_clean_guest_is_eligible():
    r = check_eligibility(guest(), car(), END)
    assert r.ok and r.first_reason is None


@pytest.mark.parametrize("age,ok", [(20, False), (21, True)])
def test_car_age_boundary(age, ok):                  # BR-01
    assert check_eligibility(guest(age=age), car(), END).ok is ok


@pytest.mark.parametrize("age,ok", [(17, False), (18, True)])
def test_bike_age_boundary(age, ok):                 # BR-01
    assert check_eligibility(guest(age=age), bike(), END).ok is ok


def test_licence_expiring_on_trip_end_date_fails():  # edge case, BR-02
    r = check_eligibility(guest(licence_valid_till=date(2026, 12, 25)), car(), END)
    assert r.reasons == (LICENCE,)


def test_licence_valid_through_end_plus_one_day_passes():
    assert check_eligibility(guest(licence_valid_till=date(2026, 12, 26)), car(), END).ok


def test_licence_expired_before_trip_fails():
    assert not check_eligibility(guest(licence_valid_till=date(2026, 12, 1)), car(), END).ok


@pytest.mark.parametrize("trust,ok", [(39, False), (40, True)])
def test_luxury_trust_boundary(trust, ok):           # BR-03
    assert check_eligibility(guest(trust_score=trust), car(Segment.LUXURY), END).ok is ok


def test_low_trust_ok_for_non_luxury():
    assert check_eligibility(guest(trust_score=10), car(Segment.SUV), END).ok
    assert check_eligibility(guest(trust_score=10), bike(), END).ok


def test_open_claim_blocks():                        # BR-04
    r = check_eligibility(guest(open_claim=Decimal(250)), car(), END)
    assert r.reasons == (OPEN_CLAIM,)


def test_all_failures_reported_in_spec_order():
    g = guest(age=19, licence_valid_till=date(2026, 12, 25), trust_score=10,
              open_claim=Decimal(1))
    r = check_eligibility(g, car(Segment.LUXURY), END)
    assert r.reasons == (AGE, LICENCE, TRUST, OPEN_CLAIM)
    assert r.first_reason == AGE