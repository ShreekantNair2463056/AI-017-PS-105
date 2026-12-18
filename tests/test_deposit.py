from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from engine.charges import compute_trip_charges
from engine.deposit import (
    DEDUCTION_ORDER,
    Dues,
    EntryType,
    block_deposit,
    deposit_amount,
    pay_claim,
    release_deposit,
    settle_deposit,
)
from engine.eligibility import OPEN_CLAIM, check_eligibility
from engine.models import (
    Booking,
    DamageItem,
    Guest,
    Segment,
    TripReport,
    Vehicle,
    VehicleType,
)
from engine.pricing import quote_trip

D = datetime
START, END = D(2026, 12, 21, 10), D(2026, 12, 21, 13)
CLOSE = D(2026, 12, 21, 13, 0)


def vehicle(segment=Segment.HATCHBACK, vtype=VehicleType.CAR):
    return Vehicle("V1", "H1", vtype, segment, 100, 5000)


def guest(trust=50):
    return Guest("G1", "A", 30, date(2027, 6, 1), trust)


def booking(**kw):
    return Booking("B1", "G1", "V1", START, END, **kw)


def ledger_for(seg=Segment.HATCHBACK, trust=50, vtype=VehicleType.CAR):
    g = guest(trust)
    return block_deposit(booking(), vehicle(seg, vtype), g), g


# ---- amount (BR-14, BR-15) ----

@pytest.mark.parametrize("segment,amount", [
    (Segment.HATCHBACK, "3000"), (Segment.SEDAN, "5000"), (Segment.SUV, "8000"),
    (Segment.LUXURY, "20000"),
])
def test_deposit_amounts(segment, amount):
    assert deposit_amount(vehicle(segment), guest(50)) == Decimal(amount)


def test_bike_deposit():
    assert deposit_amount(vehicle(Segment.BIKE, VehicleType.BIKE), guest(50)) == Decimal("1000.00")


@pytest.mark.parametrize("trust,amount", [(79, "3000.00"), (80, "1500.00"), (95, "1500.00")])
def test_trust_80_halves_deposit(trust, amount):
    assert deposit_amount(vehicle(), guest(trust)) == Decimal(amount)


def test_block_sets_booking_and_ledger():
    b, g = booking(), guest(50)
    ledger = block_deposit(b, vehicle(), g, at=START)
    assert b.deposit_blocked == Decimal("3000.00")
    assert ledger.balance == Decimal("3000.00")
    assert ledger.entries[0].kind is EntryType.BLOCK


# ---- deduction order (BR-P3) ----

def test_order_constant_matches_spec():
    assert DEDUCTION_ORDER == (
        EntryType.LATE, EntryType.FUEL, EntryType.EXCESS_KM,
        EntryType.DAMAGE, EntryType.CANCELLATION,
    )


def test_dues_within_deposit_all_deducted_and_remainder_refundable():
    ledger, g = ledger_for()
    out = settle_deposit(ledger, g, Dues(late=Decimal(150), fuel=Decimal(600)), CLOSE)
    assert out.shortfall == 0 and g.open_claim == 0
    assert out.deducted[EntryType.LATE] == Decimal("150.00")
    assert out.balance == Decimal("2250.00")


def test_charges_exceed_deposit_follow_order_and_raise_claim():
    ledger, g = ledger_for()                         # deposit 3000
    dues = Dues(late=Decimal(1000), fuel=Decimal(1200), excess_km=Decimal(600),
                damage=Decimal(1500), cancellation=Decimal(300))
    out = settle_deposit(ledger, g, dues, CLOSE)
    # 1000 + 1200 + 600 = 2800 taken first; only 200 of damage still covered.
    assert out.deducted[EntryType.LATE] == Decimal("1000.00")
    assert out.deducted[EntryType.FUEL] == Decimal("1200.00")
    assert out.deducted[EntryType.EXCESS_KM] == Decimal("600.00")
    assert out.deducted[EntryType.DAMAGE] == Decimal("200.00")
    assert out.deducted[EntryType.CANCELLATION] == Decimal("0.00")
    assert out.unpaid[EntryType.DAMAGE] == Decimal("1300.00")
    assert out.unpaid[EntryType.CANCELLATION] == Decimal("300.00")
    assert out.shortfall == Decimal("1600.00")
    assert out.balance == Decimal("0.00")
    assert g.open_claim == Decimal("1600.00")


def test_shortfall_claim_blocks_future_booking():     # BR-18 -> BR-04
    ledger, g = ledger_for()
    settle_deposit(ledger, g, Dues(damage=Decimal(5000)), CLOSE)
    r = check_eligibility(g, vehicle(), D(2027, 1, 5))
    assert OPEN_CLAIM in r.reasons


def test_paying_claim_unblocks_guest():
    ledger, g = ledger_for()
    settle_deposit(ledger, g, Dues(damage=Decimal(5000)), CLOSE)   # claim 2000
    assert pay_claim(g, Decimal(500)) == Decimal("500.00")
    assert g.has_open_claim()
    pay_claim(g, Decimal(5000))                                     # capped at what is owed
    assert not g.has_open_claim()


def test_exact_fit_leaves_no_claim():
    ledger, g = ledger_for()
    out = settle_deposit(ledger, g, Dues(damage=Decimal(3000)), CLOSE)
    assert out.shortfall == 0 and out.balance == 0 and g.open_claim == 0


def test_cannot_settle_twice():
    ledger, g = ledger_for()
    settle_deposit(ledger, g, Dues(), CLOSE)
    with pytest.raises(ValueError):
        settle_deposit(ledger, g, Dues(), CLOSE)


# ---- edge case: damage 1,500 with protection, deposit halved by trust >= 80 ----

def test_protected_1500_damage_with_halved_sedan_deposit():
    v, g = vehicle(Segment.SEDAN), guest(85)         # deposit 2500
    ledger = block_deposit(booking(protection=True), v, g)
    start = START
    quote = quote_trip(v, start, END)
    report = TripReport("B1", 0, 10, 4, 4, CLOSE, [DamageItem("dent", 1500, True)])
    charges = compute_trip_charges(v, booking(protection=True), quote, report, ledger.amount)
    assert charges.damage_liability == Decimal("1500.00")
    out = settle_deposit(ledger, g, Dues.from_charges(charges), CLOSE)
    assert out.shortfall == 0 and out.balance == Decimal("1000.00")


def test_protected_1500_damage_with_halved_bike_deposit_raises_claim():
    v = vehicle(Segment.BIKE, VehicleType.BIKE)
    g = guest(85)                                     # deposit 500
    ledger = block_deposit(booking(protection=True), v, g)
    out = settle_deposit(ledger, g, Dues(damage=Decimal(1500)), CLOSE)
    assert out.deducted[EntryType.DAMAGE] == Decimal("500.00")
    assert out.shortfall == Decimal("1000.00")


# ---- release (BR-17) ----

def settled(dues=Dues()):
    ledger, g = ledger_for()
    settle_deposit(ledger, g, dues, CLOSE)
    return ledger, g


def test_not_released_before_three_days():
    ledger, _ = settled(Dues(late=Decimal(150)))
    assert release_deposit(ledger, CLOSE + timedelta(days=3) - timedelta(minutes=1)) == 0
    assert not ledger.released


def test_released_at_three_days_with_no_claim():
    ledger, _ = settled(Dues(late=Decimal(150)))
    assert release_deposit(ledger, CLOSE + timedelta(days=3)) == Decimal("2850.00")
    assert ledger.released and ledger.balance == 0
    assert ledger.entries[-1].kind is EntryType.REFUND


def test_not_released_while_claim_open():
    ledger, _ = settled()
    assert release_deposit(ledger, CLOSE + timedelta(days=4), claim_open=True) == 0


def test_release_only_once():
    ledger, _ = settled()
    assert release_deposit(ledger, CLOSE + timedelta(days=3)) == Decimal("3000.00")
    assert release_deposit(ledger, CLOSE + timedelta(days=9)) == 0


def test_no_release_before_close():
    ledger, _ = ledger_for()
    assert release_deposit(ledger, CLOSE + timedelta(days=30)) == 0