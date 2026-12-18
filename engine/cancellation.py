"""Cancellation refunds, host credit and host penalty (BR-30 to BR-32).

Assumptions:
A-9  guest: more than 48h is 100%; 24h to 48h inclusive is 75%; under 24h is 50%;
     after the start time 0%. A cancellation exactly at the start time is "under 24h".
A-21 host: a cancellation is "late" only when under 24h before start (exactly 24h is not late).
     A late host cancellation still refunds 100% and gives the Rs 500 credit ("also" in the brief).
A-22 the refund percentage applies to the trip price (the duration charge). The protection
     fee is not part of the refund base.
A-25 "lowers host rank" is modelled as rank -= 1.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum

from .models import Booking, BookingStatus, Host
from .money import ZERO, money

H24 = timedelta(hours=24)
H48 = timedelta(hours=48)
HOST_CREDIT = Decimal("500")
HOST_PENALTY = Decimal("1000")


class CancelledBy(str, Enum):
    GUEST = "GUEST"
    HOST = "HOST"


@dataclass(frozen=True)
class CancellationResult:
    by: CancelledBy
    refund_pct: Decimal         # of the trip price
    refund_amount: Decimal      # returned to the guest
    retained_amount: Decimal    # part of the trip price the guest forfeits
    guest_credit: Decimal       # Rs 500 credit when the host cancels
    host_penalty: Decimal       # Rs 1,000 when the host cancels late
    host_rank_drop: int


def guest_refund_pct(start: datetime, now: datetime) -> Decimal:
    if now > start:
        return Decimal("0")                      # after start
    lead = start - now
    if lead > H48:
        return Decimal("1.00")
    if lead >= H24:
        return Decimal("0.75")
    return Decimal("0.50")


def guest_cancellation(trip_price: Decimal, start: datetime, now: datetime) -> CancellationResult:
    pct = guest_refund_pct(start, now)
    refund = money(trip_price * pct)
    return CancellationResult(CancelledBy.GUEST, pct, refund, money(trip_price - refund),
                              ZERO, ZERO, 0)


def host_cancellation(trip_price: Decimal, start: datetime, now: datetime) -> CancellationResult:
    late = (start - now) < H24                   # A-21
    return CancellationResult(
        CancelledBy.HOST,
        Decimal("1.00"),
        money(trip_price),
        ZERO,
        money(HOST_CREDIT),
        money(HOST_PENALTY) if late else ZERO,
        1 if late else 0,
    )


def cancel_booking(booking: Booking, by: CancelledBy, trip_price: Decimal, now: datetime,
                   host: Host | None = None) -> CancellationResult:
    """Cancel a booking, update its status and (for a late host cancel) the host rank."""
    if booking.status not in (BookingStatus.CONFIRMED, BookingStatus.ACTIVE):
        raise ValueError(f"booking {booking.booking_id} is {booking.status.value}, cannot cancel")
    if by is CancelledBy.GUEST:
        result = guest_cancellation(trip_price, booking.start, now)
    else:
        result = host_cancellation(trip_price, booking.start, now)
        if host is not None:
            host.rank -= result.host_rank_drop       # A-25
    booking.status = BookingStatus.CANCELLED
    return result