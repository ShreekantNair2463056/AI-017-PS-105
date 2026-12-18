from datetime import datetime

import pytest

from engine.timeutil import billed_days, billed_hours, is_weekend, weekend_hour_count

D = datetime


def test_exactly_24h():  # BR-06 edge: tie case
    s, e = D(2026, 12, 14, 10, 0), D(2026, 12, 15, 10, 0)
    assert billed_hours(s, e) == 24 and billed_days(s, e) == 1


def test_just_over_24h():
    s, e = D(2026, 12, 14, 10, 0), D(2026, 12, 15, 10, 1)
    assert billed_hours(s, e) == 25 and billed_days(s, e) == 2


def test_partial_hour_rounds_up():
    s = D(2026, 12, 14, 10, 0)
    assert billed_hours(s, D(2026, 12, 14, 10, 30)) == 1


def test_non_positive_duration():
    s = D(2026, 12, 14, 10, 0)
    with pytest.raises(ValueError):
        billed_hours(s, s)


@pytest.mark.parametrize("dt,expected", [
    (D(2026, 12, 18, 17, 59), False),  # Fri 17:59
    (D(2026, 12, 18, 18, 0), True),    # Fri 18:00 boundary
    (D(2026, 12, 19, 12, 0), True),    # Sat
    (D(2026, 12, 20, 23, 0), True),    # Sun
    (D(2026, 12, 21, 5, 59), True),    # Mon 05:59
    (D(2026, 12, 21, 6, 0), False),    # Mon 06:00 boundary
    (D(2026, 12, 22, 12, 0), False),   # Tue
])
def test_is_weekend(dt, expected):
    assert is_weekend(dt) is expected


def test_friday_1730_start():  # edge case from brief (A-2)
    s = D(2026, 12, 18, 17, 30)
    assert weekend_hour_count(s, 3) == 2   # 17:30 normal; 18:30, 19:30 weekend