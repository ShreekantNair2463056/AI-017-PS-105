from datetime import datetime

from engine.availability import can_extend, is_available, overlaps
from engine.models import Booking, BookingStatus

D = datetime


def bk(bid, start, end, vehicle="V1", status=BookingStatus.CONFIRMED):
    return Booking(bid, "G1", vehicle, start, end, status=status)


T10, T12, T14, T16 = (D(2026, 12, 21, h) for h in (10, 12, 14, 16))


def test_overlap_basics():
    assert overlaps(T10, T14, T12, T16)
    assert not overlaps(T10, T12, T12, T14)          # back-to-back, A-1
    assert not overlaps(T10, T12, T14, T16)


def test_is_available_free_vehicle():
    assert is_available("V1", T10, T12, [])


def test_is_available_blocked_by_overlap():
    assert not is_available("V1", T10, T14, [bk("B1", T12, T16)])


def test_back_to_back_allowed():
    assert is_available("V1", T10, T12, [bk("B1", T12, T16)])


def test_other_vehicle_and_inactive_ignored():
    existing = [
        bk("B1", T10, T16, vehicle="V2"),
        bk("B2", T10, T16, status=BookingStatus.CANCELLED),
        bk("B3", T10, T16, status=BookingStatus.CLOSED),
    ]
    assert is_available("V1", T12, T14, existing)


def test_exclude_self():
    mine = bk("B1", T10, T14)
    assert is_available("V1", T10, T16, [mine], exclude_booking_id="B1")


# ---- extension (BR-36) ----

def running():
    return bk("B1", T10, T12, status=BookingStatus.ACTIVE)


def test_extend_with_no_next_booking():
    assert can_extend(running(), T14, [running()])


def test_extend_next_booking_exactly_two_hours_after_new_end_allowed():  # edge case, A-11
    nxt = bk("B2", D(2026, 12, 21, 16), D(2026, 12, 21, 20))
    assert can_extend(running(), T14, [running(), nxt])      # new end 14:00, next 16:00


def test_extend_blocked_when_gap_under_two_hours():
    nxt = bk("B2", D(2026, 12, 21, 15, 59), D(2026, 12, 21, 20))
    assert not can_extend(running(), T14, [running(), nxt])


def test_extend_blocked_when_new_end_overlaps_next():
    nxt = bk("B2", D(2026, 12, 21, 13), D(2026, 12, 21, 20))
    assert not can_extend(running(), T14, [running(), nxt])


def test_extend_ignores_cancelled_and_other_vehicle():
    others = [
        bk("B2", D(2026, 12, 21, 15), D(2026, 12, 21, 20), status=BookingStatus.CANCELLED),
        bk("B3", D(2026, 12, 21, 15), D(2026, 12, 21, 20), vehicle="V2"),
    ]
    assert can_extend(running(), T14, [running(), *others])


def test_only_running_trip_can_extend():
    assert not can_extend(bk("B1", T10, T12), T14, [])       # still CONFIRMED


def test_new_end_must_be_later():
    assert not can_extend(running(), T12, [running()])
    assert not can_extend(running(), T10, [running()])