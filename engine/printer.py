"""All text layout lives here. Change this file when the expected output format is known.

Each function returns a list of lines. Two groups:
  documents (quote, bill, ledger, statement): the four things the brief says to print.
  event lines (booking, trip, cancel...): progress messages, switched off with --quiet.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from .cancellation import CancellationResult
from .deposit import DEDUCTION_ORDER, DepositLedger, EntryType
from .models import Booking
from .money import fmt
from .service import Bill, ExtensionResult, QuoteResult, Rejection
from .settlement import HostStatement

LABEL_W = 44
AMOUNT_W = 12

_DEDUCTION_LABELS = {
    EntryType.LATE: "late fee",
    EntryType.FUEL: "fuel",
    EntryType.EXCESS_KM: "excess km",
    EntryType.DAMAGE: "damage",
    EntryType.CANCELLATION: "cancellation dues",
}


def dt(value: datetime | None) -> str:
    return "-" if value is None else value.strftime("%Y-%m-%d %H:%M")


def _row(label: str, amount) -> str:
    return f"  {label:<{LABEL_W}}{fmt(amount):>{AMOUNT_W}}"


def _kv(label: str, text: str) -> str:
    return f"  {label:<16}{text}"


# ---- documents -------------------------------------------------------------

def quote_lines(q: QuoteResult) -> list[str]:
    p = q.quote
    lines = [
        f"QUOTE {q.guest_id} {q.vehicle_id}",
        _kv("Period", f"{dt(q.start)} to {dt(q.end)}"),
        _kv("Mode", f"{p.mode.value} ({p.billed_hours} h / {p.billed_days} d billed, "
                    f"{p.weekend_hours} weekend h)"),
        _kv("Hourly price", fmt(p.hourly_cost)),
        _kv("Daily price", fmt(p.daily_cost)),
        _kv("Trip price", fmt(p.duration_charge)),
        _kv("Km allowance", f"{p.allowance_km} km"),
        _kv("Protection fee", fmt(q.protection_fee) if q.protection else "not taken"),
        _kv("Deposit", fmt(q.deposit)),
    ]
    return lines


def quote_rejected_lines(guest_id: str, vehicle_id: str, r: Rejection) -> list[str]:
    return [f"QUOTE {guest_id} {vehicle_id}", _kv("Rejected", ", ".join(r.reasons))]


def bill_lines(b: Bill) -> list[str]:
    o = b.outcome
    lines = [f"BILL {b.booking_id} guest {b.guest_id} vehicle {b.vehicle_id}"]
    lines.append(_row(f"Trip price ({b.mode.value})", b.duration_charge))
    if b.extension_hours:
        lines.append(_row(f"Extension ({b.extension_hours} h)", b.extension_charge))
    lines.append(_row("Protection fee", b.protection_fee))
    excess = max(0, b.km_driven - b.allowance_km)
    lines.append(_row(f"Excess km ({excess} km x {fmt(b.excess_rate)})", b.excess_km_charge))
    lines.append(_row(f"Late fee ({b.late_hours} started h)", b.late_charge))
    lines.append(_row("Inconvenience fee", b.inconvenience_fee))
    lines.append(_row(f"Fuel ({b.fuel_short}/8 short)", b.fuel_charge))
    lines.append(_row(f"Damage liability (assessed {fmt(b.damage_assessed)})", b.damage_liability))
    lines.append(_row("TOTAL BILL", b.total))
    lines.append(_row("Deposit held", b.deposit_held))
    for kind in DEDUCTION_ORDER:
        amount = o.deducted[kind]
        if amount > 0 or kind is not EntryType.CANCELLATION:
            lines.append(_row(f"Deducted: {_DEDUCTION_LABELS[kind]}", amount))
    lines.append(_row("Unpaid, raised as claim", o.shortfall))
    lines.append(_row(f"Deposit refundable from {dt(b.release_date)}", o.balance))
    return lines


def ledger_lines(ledger: DepositLedger) -> list[str]:
    lines = [f"LEDGER {ledger.booking_id} guest {ledger.guest_id}"]
    balance = Decimal("0")
    for e in ledger.entries:
        if e.kind is EntryType.BLOCK:
            balance += e.amount
            signed = e.amount
        elif e.kind is EntryType.CLAIM:
            signed = e.amount                       # informational, balance unchanged
        else:
            balance -= e.amount
            signed = -e.amount
        lines.append(f"  {e.kind.value:<14}{dt(e.at):<18}{fmt(signed):>{AMOUNT_W}}"
                     f"{fmt(balance):>{AMOUNT_W}}")
    lines.append(_row("Balance held", ledger.balance))
    lines.append(_row("Claim raised", ledger.claim))
    lines.append(_kv("Release date", dt(ledger.release_date)))
    return lines


def statement_lines(s: HostStatement) -> list[str]:
    lines = [f"HOST STATEMENT {s.host_id}"]
    for t in s.trips:
        pct = int(t.commission_rate * 100)
        lines.append(f"  Trip {t.booking_id}")
        lines.append(_row("  Trip price", t.trip_price))
        lines.append(_row(f"  Commission ({pct}%)", -t.commission))
        lines.append(_row("  Late charges", t.late_pass))
        lines.append(_row("  Fuel charges", t.fuel_pass))
        lines.append(_row("  Damage recovery", t.damage_recovery))
        lines.append(_row("  Handling fee (5%)", -t.handling_fee))
        lines.append(_row("  Net payout", t.net_payout))
        lines.append(_row("  Protection fee (kept by platform)", t.protection_fee))
    for a in s.adjustments:
        lines.append(_row(f"Adjustment {a.booking_id} {a.reason}", a.amount))
    lines.append(_row("TOTAL NET PAYOUT", s.net_total))
    return lines


# ---- event lines -------------------------------------------------------------

def booking_line(b: Booking, deposit: Decimal, price: Decimal) -> str:
    return (f"BOOKING {b.booking_id} CONFIRMED mode={b.mode.value} price={fmt(price)} "
            f"deposit={fmt(deposit)}")


def booking_rejected_line(booking_id: str, r: Rejection) -> str:
    return f"BOOKING {booking_id} REJECTED {','.join(r.reasons)}"


def trip_started_line(booking_id: str) -> str:
    return f"TRIP {booking_id} STARTED"


def extension_line(e: ExtensionResult) -> str:
    return (f"EXTENSION {e.booking_id} OK +{e.hours}h charge={fmt(e.charge)} "
            f"new_end={dt(e.new_end)}")


def extension_rejected_line(booking_id: str, r: Rejection) -> str:
    return f"EXTENSION {booking_id} REJECTED {','.join(r.reasons)}"


def trip_closed_line(b: Bill) -> str:
    return (f"TRIP {b.booking_id} CLOSED total={fmt(b.total)} "
            f"refund_after_hold={fmt(b.outcome.balance)} claim={fmt(b.outcome.shortfall)}")


def cancelled_line(booking_id: str, r: CancellationResult) -> str:
    return (f"CANCELLED {booking_id} BY {r.by.value} refund={fmt(r.refund_amount)} "
            f"credit={fmt(r.guest_credit)} penalty={fmt(r.host_penalty)}")


def released_line(booking_id: str, amount: Decimal) -> str:
    return f"DEPOSIT {booking_id} RELEASED {fmt(amount)}"


def claim_paid_line(guest_id: str, paid: Decimal, remaining: Decimal) -> str:
    return f"CLAIM {guest_id} PAID {fmt(paid)} remaining={fmt(remaining)}"