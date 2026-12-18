"""Vehicle availability and extension gap (BR-05, BR-36).

Assumptions: A-1 (back-to-back bookings are allowed), A-11 (a gap of exactly
2 hours is allowed; only a gap below 2 hours blocks an extension).
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from .models import Booking, BookingStatus

EXTENSION_GAP = timedelta(hours=2)

# Only these statuses hold the vehicle.
_BLOCKING = (BookingStatus.CONFIRMED, BookingStatus.ACTIVE)


def overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    """Half-open interval overlap: end == next start is NOT an overlap (A-1)."""
    return a_start < b_end and b_start < a_end


def _blocking(bookings: Iterable[Booking], vehicle_id: str, exclude_id: str | None):
    for b in bookings:
        if b.vehicle_id == vehicle_id and b.status in _BLOCKING and b.booking_id != exclude_id:
            yield b


def is_available(vehicle_id: str, start: datetime, end: datetime,
                 bookings: Iterable[Booking], exclude_booking_id: str | None = None) -> bool:
    """BR-05: no overlapping confirmed or active booking on the vehicle."""
    return not any(
        overlaps(start, end, b.start, b.end)
        for b in _blocking(bookings, vehicle_id, exclude_booking_id)
    )


def can_extend(booking: Booking, new_end: datetime, bookings: Iterable[Booking]) -> bool:
    """BR-36: a running trip may be extended if no other booking on the vehicle
    starts within 2 hours of the new end (exactly 2 hours is allowed)."""
    if booking.status is not BookingStatus.ACTIVE:
        return False
    if new_end <= booking.end:
        return False
    for other in _blocking(bookings, booking.vehicle_id, booking.booking_id):
        if other.start >= booking.start and other.start < new_end + EXTENSION_GAP:
            return False
    return True