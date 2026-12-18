from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from engine.cancellation import (
    CancelledBy,
    cancel_booking,
    guest_cancellation,
    guest_refund_pct,
    host_cancellation,
)
from engine.models import Booking, BookingStatus, Host

D = datetime
START = D(2026, 12, 25, 12, 0)
PRICE = Decimal(1000)


def before(**kw):
    return START - timedelta(**kw)


# ---- guest tiers (BR-30, A-9) ----

@pytest.mark.parametrize("now,pct", [
    (before(hours=72), "1.00"),
    (before(hours=48, minutes=1), "1.00"),
    (before(hours=48), "0.75"),                  # exactly 48h
    (before(hours=30), "0.75"),
    (before(hours=24), "0.75"),                  # exactly 24h
    (before(hours=23, minutes=59), "0.50"),
    (before(hours=1), "0.50"),
    (START, "0.50"),                             # at the start instant
    (START + timedelta(seconds=1), "0"),         # after start
    (START + timedelta(hours=5), "0"),
])
def test_guest_refund_tiers(now, pct):
    assert guest_refund_pct(START, now) == Decimal(pct)


def test_guest_refund_amounts():
    assert guest_cancellation(PRICE, START, before(hours=72)).refund_amount == Decimal("1000.00")
    r = guest_cancellation(PRICE, START, before(hours=30))
    assert r.refund_amount == Decimal("750.00") and r.retained_amount == Decimal("250.00")
    assert guest_cancellation(PRICE, START, before(hours=5)).refund_amount == Decimal("500.00")
    r0 = guest_cancellation(PRICE, START, START + timedelta(hours=1))
    assert r0.refund_amount == 0 and r0.retained_amount == Decimal("1000.00")


def test_guest_refund_rounds_half_up():
    r = guest_cancellation(Decimal("333.33"), START, before(hours=30))   # 249.9975
    assert r.refund_amount == Decimal("250.00")


def test_guest_cancel_has_no_host_effects():
    r = guest_cancellation(PRICE, START, before(hours=5))
    assert r.guest_credit == 0 and r.host_penalty == 0 and r.host_rank_drop == 0


# ---- host (BR-31, BR-32, A-21) ----

def test_host_cancel_early_refunds_and_credits():
    r = host_cancellation(PRICE, START, before(hours=25))
    assert r.refund_amount == Decimal("1000.00")
    assert r.guest_credit == Decimal("500.00")
    assert r.host_penalty == 0 and r.host_rank_drop == 0


def test_host_cancel_exactly_24h_is_not_late():
    assert host_cancellation(PRICE, START, before(hours=24)).host_penalty == 0


def test_host_cancel_late_adds_penalty_and_rank_drop():
    r = host_cancellation(PRICE, START, before(hours=23))
    assert r.refund_amount == Decimal("1000.00")          # still a full refund
    assert r.guest_credit == Decimal("500.00")
    assert r.host_penalty == Decimal("1000.00") and r.host_rank_drop == 1


def test_host_cancel_after_start_counts_as_late():
    assert host_cancellation(PRICE, START, START + timedelta(hours=1)).host_penalty == 1000


# ---- cancel_booking ----

def booking(status=BookingStatus.CONFIRMED):
    return Booking("B1", "G1", "V1", START, START + timedelta(hours=4), status=status)


def test_cancel_by_guest_sets_status():
    b = booking()
    cancel_booking(b, CancelledBy.GUEST, PRICE, before(hours=72))
    assert b.status is BookingStatus.CANCELLED


def test_late_host_cancel_lowers_rank():
    b, h = booking(), Host("H1", rank=5)
    cancel_booking(b, CancelledBy.HOST, PRICE, before(hours=2), host=h)
    assert h.rank == 4 and b.status is BookingStatus.CANCELLED


def test_early_host_cancel_keeps_rank():
    b, h = booking(), Host("H1", rank=5)
    cancel_booking(b, CancelledBy.HOST, PRICE, before(hours=40), host=h)
    assert h.rank == 5


@pytest.mark.parametrize("status", [BookingStatus.CLOSED, BookingStatus.CANCELLED])
def test_cannot_cancel_finished_booking(status):
    with pytest.raises(ValueError):
        cancel_booking(booking(status), CancelledBy.GUEST, PRICE, before(hours=72))