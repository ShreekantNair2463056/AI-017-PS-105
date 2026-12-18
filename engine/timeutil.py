"""Time helpers: billed units and the weekend window (BR-06, BR-10, A-2)."""
from datetime import datetime, timedelta

HOUR = timedelta(hours=1)
DAY = timedelta(hours=24)


def _ceil_div(td: timedelta, unit: timedelta) -> int:
    secs, unit_secs = int(td.total_seconds()), int(unit.total_seconds())
    return -(-secs // unit_secs)


def billed_hours(start: datetime, end: datetime) -> int:
    """Duration rounded up to whole hours (BR-06)."""
    if end <= start:
        raise ValueError("end must be after start")
    return _ceil_div(end - start, HOUR)


def billed_days(start: datetime, end: datetime) -> int:
    """Duration rounded up to whole days (BR-06)."""
    if end <= start:
        raise ValueError("end must be after start")
    return _ceil_div(end - start, DAY)


def is_weekend(dt: datetime) -> bool:
    """True inside the weekend window: Fri 18:00 (inclusive) to Mon 06:00 (exclusive) (BR-10)."""
    wd, h = dt.weekday(), dt.hour
    if wd == 4:            # Friday
        return h >= 18
    if wd in (5, 6):       # Saturday, Sunday
        return True
    if wd == 0:            # Monday
        return h < 6
    return False


def weekend_hour_count(start: datetime, hours: int) -> int:
    """Of `hours` billed hours from `start`, how many are weekend hours.
    Each billed hour is classified by its start time (A-2)."""
    return sum(is_weekend(start + i * HOUR) for i in range(hours))