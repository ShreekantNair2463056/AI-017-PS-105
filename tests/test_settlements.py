from datetime import datetime
from decimal import Decimal

import pytest

from engine.charges import ChargeBreakdown, LateCharges
from engine.models import Booking, Host, Segment, Vehicle, VehicleType
from engine.pricing import quote_trip
from engine.settlement import HostStatement, commission_rate, settle_trip

D = datetime
START, END = D(2026, 12, 21, 10), D(2026, 12, 21, 20)     # Monday, 10h weekday trip


def vehicle():
    return Vehicle("V1", "H1", VehicleType.CAR, Segment.SEDAN, 100, 5000)


def charges(excess=0, late=0, inconvenience=0, fuel=0, damage=0):
    return ChargeBreakdown(
        excess_km=Decimal(excess),
        late=LateCharges(1 if late else 0, Decimal(late), Decimal(inconvenience)),
        fuel=Decimal(fuel),
        damage_assessed=Decimal(damage),
        damage_liability=Decimal(damage),
    )


@pytest.mark.parametrize("trips,rate", [
    (0, "0.20"), (9, "0.20"),
    (10, "0.15"),                 # edge case: exactly 10 completed trips
    (49, "0.15"),
    (50, "0.12"), (200, "0.12"),
])
def test_commission_tiers(trips, rate):
    assert commission_rate(trips) == Decimal(rate)


def test_full_settlement_for_host_with_exactly_10_trips():
    host = Host("H1", completed_trips=10)
    b = Booking("B1", "G1", "V1", START, END, protection=True)
    q = quote_trip(vehicle(), START, END)                       # 10h x 100 = 1000
    s = settle_trip(host, b, q, charges(excess=180, late=150, fuel=1200, damage=800))

    assert s.trip_price == Decimal("1180.00")                   # 1000 + 180 excess km
    assert s.commission_rate == Decimal("0.15")
    assert s.commission == Decimal("177.00")
    assert s.late_pass == Decimal("150.00") and s.fuel_pass == Decimal("1200.00")
    assert s.damage_recovery == Decimal("800.00") and s.handling_fee == Decimal("40.00")
    assert s.protection_fee == Decimal("150.00")                # min fee; platform keeps it
    # 1180 - 177 + 150 + 1200 + 800 - 40
    assert s.net_payout == Decimal("3113.00")
    assert host.completed_trips == 11


def test_late_inconvenience_fee_passes_to_host():
    host = Host("H1")
    b = Booking("B1", "G1", "V1", START, END)
    q = quote_trip(vehicle(), START, END)
    s = settle_trip(host, b, q, charges(late=1250, inconvenience=1000))
    assert s.late_pass == Decimal("2250.00")
    # 1000 - 200 commission + 2250
    assert s.net_payout == Decimal("3050.00")


def test_no_protection_no_fee_and_payout_excludes_it():
    host = Host("H1", completed_trips=60)
    b = Booking("B1", "G1", "V1", START, END, protection=False)
    q = quote_trip(vehicle(), START, END)
    s = settle_trip(host, b, q, charges())
    assert s.protection_fee == 0
    assert s.commission == Decimal("120.00")                    # 12% of 1000
    assert s.net_payout == Decimal("880.00")


def test_protection_fee_is_not_in_commission_base_or_payout():   # A-13
    host = Host("H1")
    with_p = settle_trip(host, Booking("B1", "G1", "V1", START, END, protection=True),
                         quote_trip(vehicle(), START, END), charges())
    host2 = Host("H1")
    without = settle_trip(host2, Booking("B2", "G1", "V1", START, END, protection=False),
                          quote_trip(vehicle(), START, END), charges())
    assert with_p.commission == without.commission
    assert with_p.net_payout == without.net_payout


def test_host_counted_after_each_settlement():
    host = Host("H1", completed_trips=9)
    q = quote_trip(vehicle(), START, END)
    first = settle_trip(host, Booking("B1", "G1", "V1", START, END), q, charges())
    second = settle_trip(host, Booking("B2", "G1", "V1", START, END), q, charges())
    assert first.commission_rate == Decimal("0.20")             # 9 completed before it
    assert second.commission_rate == Decimal("0.15")            # now 10 completed


# ---- host statement ----

def test_statement_totals_with_penalty():
    host = Host("H1")
    q = quote_trip(vehicle(), START, END)
    st = HostStatement("H1")
    st.add_trip(settle_trip(host, Booking("B1", "G1", "V1", START, END), q, charges()))
    st.add_trip(settle_trip(host, Booking("B2", "G1", "V1", START, END), q, charges()))
    st.add_penalty("B3", Decimal("1000"))
    assert st.total_payout == Decimal("1600.00")                # 2 x (1000 - 200)
    assert st.total_adjustments == Decimal("-1000.00")
    assert st.net_total == Decimal("600.00")


def test_statement_rejects_other_hosts_trip():
    host = Host("H2")
    q = quote_trip(vehicle(), START, END)
    s = settle_trip(host, Booking("B1", "G1", "V1", START, END), q, charges())
    with pytest.raises(ValueError):
        HostStatement("H1").add_trip(s)