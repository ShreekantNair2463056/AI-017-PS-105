"""End-to-end tests through the command parser: the eight edge cases from the brief,
plus parser errors and quiet mode. Dec 21 2026 is a Monday (weekday pricing)."""
from datetime import date, timedelta

import pytest

from engine.commands import CommandRunner, parse_damages, parse_dt, parse_flag

BASE = """
REGISTER_HOST|H1|Asha
REGISTER_VEHICLE|V1|H1|CAR|SEDAN|100|1500|Bengaluru
REGISTER_VEHICLE|V2|H1|BIKE|BIKE|40|300|Bengaluru
REGISTER_VEHICLE|V3|H1|CAR|HATCHBACK|50|1200|Bengaluru
REGISTER_GUEST|G1|Ravi|30|2027-06-30|50
REGISTER_GUEST|G2|Meena|30|2027-06-30|85
REGISTER_GUEST|G3|Old|30|2026-12-25|50
"""


def run(text, quiet=False):
    return CommandRunner(emit_events=not quiet).run((BASE + text).splitlines())


def find(out, needle):
    for line in out:
        if needle in line:
            return line
    raise AssertionError(f"{needle!r} not found in:\n" + "\n".join(out))


def trip(bid="B1", vehicle="V1", guest="G1", start="2026-12-21T10:00", end="2026-12-21T13:00",
         protect="N", fuel_in=4, fuel_out=4, odo_out=10, returned="2026-12-21T13:00", damages=""):
    return (f"BOOK|{bid}|{guest}|{vehicle}|{start}|{end}|{protect}\n"
            f"START_TRIP|{bid}|0|{fuel_in}\n"
            f"END_TRIP|{bid}|{odo_out}|{fuel_out}|{returned}|{damages}\n"
            f"PRINT_BILL|{bid}\n")


# ---- the eight edge cases ----

def test_exactly_24h_trip_tie_goes_hourly():
    out = run("QUOTE|G1|V3|2026-12-21T10:00|2026-12-22T10:00")      # 24 x 50 = 1200 = daily
    assert "HOURLY (24 h / 1 d billed" in find(out, "Mode")
    assert find(out, "Trip price").endswith("1,200.00")
    assert find(out, "Km allowance").endswith("360 km")


@pytest.mark.parametrize("returned,hours,amount", [
    ("2026-12-21T13:30", 0, "0.00"),         # exactly 30 minutes late: grace
    ("2026-12-21T13:31", 1, "150.00"),       # 31 minutes: one started hour at 1.5x
])
def test_return_30_minutes_late(returned, hours, amount):
    out = run(trip(returned=returned))
    line = find(out, "Late fee")
    assert f"({hours} started h)" in line and line.endswith(amount)


def test_bike_fuel_3_of_8_from_4_of_8():
    out = run(trip(vehicle="V2", end="2026-12-21T12:00", returned="2026-12-21T12:00", fuel_out=3))
    line = find(out, "Fuel")
    assert "(1/8 short)" in line and line.endswith("150.00")


def test_protected_1500_damage_with_trust_halved_deposit():
    out = run(trip(guest="G2", protect="Y", damages="dent/1500/Y"))
    assert find(out, "Deposit held").endswith("2,500.00")           # sedan 5,000 halved
    assert find(out, "Damage liability (assessed 1,500.00)").endswith("1,500.00")
    assert find(out, "Unpaid, raised as claim").endswith("0.00")
    assert find(out, "Deposit refundable from 2026-12-24 13:00").endswith("1,000.00")


def test_extension_when_next_booking_starts_in_exactly_2_hours():
    out = run(
        "BOOK|B1|G1|V1|2026-12-21T10:00|2026-12-21T12:00\n"
        "BOOK|B2|G2|V1|2026-12-21T16:00|2026-12-21T18:00\n"
        "START_TRIP|B1|0|4\n"
        "EXTEND|B1|2026-12-21T14:00\n"        # next booking is exactly 2 h after the new end
        "EXTEND|B1|2026-12-21T14:01\n"        # 1 h 59 min gap
    )
    assert "EXTENSION B1 OK +2h" in find(out, "EXTENSION B1 OK")
    assert find(out, "EXTENSION B1 REJECTED") .endswith("EXTENSION_BLOCKED")


def test_weekend_multiplier_on_friday_1730_start():
    out = run("QUOTE|G1|V1|2026-12-18T17:30|2026-12-18T20:30")      # Friday
    assert "2 weekend h" in find(out, "Mode")
    assert find(out, "Trip price").endswith("340.00")                 # 100 + 2 x 120


def test_host_with_exactly_10_completed_trips_gets_15_percent():
    lines = []
    for i in range(1, 12):
        day = date(2027, 1, 4) + timedelta(days=i)
        lines.append(f"BOOK|T{i}|G1|V1|{day}T10:00|{day}T11:00|N")
        lines.append(f"START_TRIP|T{i}|0|4")
        lines.append(f"END_TRIP|T{i}|10|4|{day}T11:00")
    out = run("\n".join(lines) + "\nPRINT_STATEMENT|H1\n")
    text = "\n".join(out)
    assert text.count("Commission (20%)") == 10
    assert text.count("Commission (15%)") == 1
    assert text.index("Trip T11") < text.index("Commission (15%)")    # only the 11th trip


def test_licence_expiring_on_trip_end_date_is_rejected():
    out = run("BOOK|B1|G3|V1|2026-12-25T10:00|2026-12-25T18:00|N")    # G3 licence ends Dec 25
    assert find(out, "BOOKING B1").endswith("REJECTED LICENCE")
    ok = run("BOOK|B1|G3|V1|2026-12-24T10:00|2026-12-24T18:00|N")     # ends the day before
    assert "CONFIRMED" in find(ok, "BOOKING B1")


# ---- damage window and cancellation through commands ----

@pytest.mark.parametrize("reported,assessed", [
    ("2026-12-22T13:00", "500.00"),          # exactly 24 h after return: counts
    ("2026-12-22T14:00", "0.00"),            # 25 h: too late
])
def test_damage_reporting_window(reported, assessed):
    out = run(trip(damages=f"dent/500/Y/{reported}"))
    assert f"(assessed {assessed})" in find(out, "Damage liability")


@pytest.mark.parametrize("now,refund", [
    ("2026-12-22T10:00", "300.00"),          # 72 h before: 100%
    ("2026-12-24T04:00", "225.00"),          # 30 h before: 75%
    ("2026-12-25T05:00", "150.00"),          # 5 h before: 50%
    ("2026-12-25T11:00", "0.00"),            # after start: 0%
])
def test_guest_cancellation_tiers(now, refund):
    out = run("BOOK|B1|G1|V1|2026-12-25T10:00|2026-12-25T13:00|N\n"
              f"CANCEL|B1|GUEST|{now}\n")
    assert f"refund={refund}" in find(out, "CANCELLED B1")


# ---- parsing, errors, quiet mode ----

def test_errors_do_not_stop_the_run():
    out = run("BOGUS|x\n"
              "BOOK|B1\n"
              "QUOTE|G1|V1|not-a-date|2026-12-21T10:00\n"
              "QUOTE|G9|V1|2026-12-21T10:00|2026-12-21T12:00\n"
              "REGISTER_VEHICLE|V9|H1|TRUCK|SEDAN|1|2|x\n"
              "QUOTE|G1|V1|2026-12-21T10:00|2026-12-21T12:00\n")
    errors = [l for l in out if l.startswith("ERROR")]
    assert len(errors) == 5
    assert "unknown command BOGUS" in errors[0]
    assert "takes" in errors[1]
    assert "unknown guest G9" in errors[3]
    assert "QUOTE G1 V1" in out                        # the last, valid command still ran


def test_comments_and_blank_lines_ignored():
    assert run("# a comment\n\n   \n") == []


def test_cannot_end_a_trip_that_never_started():
    out = run("BOOK|B1|G1|V1|2026-12-21T10:00|2026-12-21T13:00|N\n"
              "END_TRIP|B1|10|4|2026-12-21T13:00\n")
    assert "cannot end" in find(out, "ERROR")


def test_quiet_mode_prints_only_documents():
    out = run(trip(), quiet=True)
    assert not any(l.startswith(("BOOKING", "TRIP", "EXTENSION")) for l in out)
    assert find(out, "BILL B1")


def test_parse_helpers():
    assert parse_flag("y") is True and parse_flag("N") is False
    with pytest.raises(ValueError):
        parse_flag("maybe")
    assert parse_dt("2026-12-21 10:00").hour == 10
    items = parse_damages("dent/1500/Y;scratch/200/N/2026-12-22T09:00")
    assert len(items) == 2 and items[0].photo and items[1].reported_at.hour == 9
    assert parse_damages("") == [] and parse_damages("-") == []
    with pytest.raises(ValueError):
        parse_damages("dent/1500")