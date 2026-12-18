"""Command-file parser and dispatcher. Only the file format lives here.

Format (a guess until the Week 2 sample files arrive): one command per line,
fields separated by '|', blank lines and lines starting with '#' ignored.
Datetimes are ISO ('2026-12-21T10:00'), flags are Y/N.

  REGISTER_HOST|host|name
  REGISTER_VEHICLE|vehicle|host|CAR/BIKE|segment|hourly|daily|city
  REGISTER_GUEST|guest|name|age|licence_valid_till|trust
  QUOTE|guest|vehicle|start|end[|protection]
  BOOK|booking|guest|vehicle|start|end[|protection]
  START_TRIP|booking|odometer|fuel_eighths
  EXTEND|booking|new_end
  END_TRIP|booking|odometer|fuel_eighths|return_time[|damages]
        damages = item/amount/photoY-N[/reported_at] joined by ';'
  CANCEL|booking|GUEST/HOST|time
  RELEASE|booking|time        RELEASE_DUE|time        PAY_CLAIM|guest|amount
  PRINT_BILL|booking   PRINT_LEDGER|booking   PRINT_STATEMENT|host
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from . import printer
from .cancellation import CancelledBy
from .models import DamageItem, Segment, VehicleType
from .money import to_decimal
from .service import EngineError, ExtensionResult, Marketplace, QuoteResult, Rejection

# command -> (min args, max args)
ARITY = {
    "REGISTER_HOST": (1, 2),
    "REGISTER_VEHICLE": (7, 7),
    "REGISTER_GUEST": (5, 5),
    "QUOTE": (4, 5),
    "BOOK": (5, 6),
    "START_TRIP": (3, 3),
    "EXTEND": (2, 2),
    "END_TRIP": (4, 5),
    "CANCEL": (3, 3),
    "RELEASE": (2, 2),
    "RELEASE_DUE": (1, 1),
    "PAY_CLAIM": (2, 2),
    "PRINT_BILL": (1, 1),
    "PRINT_LEDGER": (1, 1),
    "PRINT_STATEMENT": (1, 1),
}

_TRUE = {"Y", "YES", "TRUE", "1"}
_FALSE = {"N", "NO", "FALSE", "0"}


def parse_dt(text: str) -> datetime:
    return datetime.fromisoformat(text.strip())


def parse_flag(text: str) -> bool:
    t = text.strip().upper()
    if t in _TRUE:
        return True
    if t in _FALSE:
        return False
    raise ValueError(f"expected Y or N, got '{text}'")


def parse_damages(text: str) -> list[DamageItem]:
    if not text or text.strip() in ("", "-"):
        return []
    items = []
    for chunk in text.split(";"):
        parts = [p.strip() for p in chunk.split("/")]
        if len(parts) not in (3, 4):
            raise ValueError(f"bad damage item '{chunk}' (want item/amount/photo[/reported_at])")
        reported = parse_dt(parts[3]) if len(parts) == 4 else None
        items.append(DamageItem(parts[0], to_decimal(parts[1]), parse_flag(parts[2]), reported))
    return items


class CommandRunner:
    def __init__(self, market: Marketplace | None = None, emit_events: bool = True) -> None:
        self.market = market or Marketplace()
        self.emit_events = emit_events

    # ---- driver ----

    def run(self, lines) -> list[str]:
        out: list[str] = []
        for lineno, raw in enumerate(lines, start=1):
            out.extend(self.run_line(raw, lineno))
        return out

    def run_line(self, raw: str, lineno: int = 0) -> list[str]:
        line = raw.strip()
        if not line or line.startswith("#"):
            return []
        parts = [p.strip() for p in line.split("|")]
        name, args = parts[0].upper(), parts[1:]
        try:
            handler = getattr(self, "cmd_" + name.lower(), None)
            if handler is None or name not in ARITY:
                raise EngineError(f"unknown command {name}")
            lo, hi = ARITY[name]
            if not lo <= len(args) <= hi:
                raise EngineError(f"{name} takes {lo}-{hi} fields, got {len(args)}")
            return handler(*args)
        except (EngineError, ValueError, ArithmeticError) as exc:
            return [f"ERROR line {lineno} {name}: {exc}"]

    # ---- helpers ----

    def _events(self, *lines: str) -> list[str]:
        return list(lines) if self.emit_events else []

    @staticmethod
    def _doc(lines: list[str]) -> list[str]:
        return lines + [""]                        # blank line after each printed document

    # ---- registration ----

    def cmd_register_host(self, host_id, name=""):
        self.market.register_host(host_id, name)
        return []

    def cmd_register_vehicle(self, vid, host, vtype, segment, hourly, daily, city):
        self.market.register_vehicle(vid, host, VehicleType(vtype.upper()),
                                     Segment(segment.upper()), hourly, daily, city)
        return []

    def cmd_register_guest(self, gid, name, age, licence, trust):
        self.market.register_guest(gid, name, int(age), date.fromisoformat(licence), int(trust))
        return []

    # ---- quote and book ----

    def cmd_quote(self, gid, vid, start, end, protection="N"):
        result = self.market.quote(gid, vid, parse_dt(start), parse_dt(end), parse_flag(protection))
        if isinstance(result, Rejection):
            return self._doc(printer.quote_rejected_lines(gid, vid, result))
        return self._doc(printer.quote_lines(result))

    def cmd_book(self, bid, gid, vid, start, end, protection="N"):
        result = self.market.book(bid, gid, vid, parse_dt(start), parse_dt(end),
                                  parse_flag(protection))
        if isinstance(result, Rejection):
            return self._events(printer.booking_rejected_line(bid, result))
        price = self.market.records[bid].quote.duration_charge
        return self._events(printer.booking_line(result, result.deposit_blocked, price))

    # ---- trip lifecycle ----

    def cmd_start_trip(self, bid, odometer, fuel):
        self.market.start_trip(bid, int(odometer), int(fuel))
        return self._events(printer.trip_started_line(bid))

    def cmd_extend(self, bid, new_end):
        result = self.market.extend(bid, parse_dt(new_end))
        if isinstance(result, ExtensionResult):
            return self._events(printer.extension_line(result))
        return self._events(printer.extension_rejected_line(bid, result))

    def cmd_end_trip(self, bid, odometer, fuel, returned, damages=""):
        bill = self.market.end_trip(bid, int(odometer), int(fuel), parse_dt(returned),
                                    parse_damages(damages))
        return self._events(printer.trip_closed_line(bill))

    def cmd_cancel(self, bid, by, now):
        result = self.market.cancel(bid, CancelledBy(by.upper()), parse_dt(now))
        return self._events(printer.cancelled_line(bid, result))

    # ---- deposits and claims ----

    def cmd_release(self, bid, now):
        amount = self.market.release(bid, parse_dt(now))
        return self._events(printer.released_line(bid, amount)) if amount > 0 else []

    def cmd_release_due(self, now):
        released = self.market.release_due(parse_dt(now))
        return self._events(*(printer.released_line(b, a) for b, a in released))

    def cmd_pay_claim(self, gid, amount):
        paid, remaining = self.market.pay_claim(gid, to_decimal(amount))
        return self._events(printer.claim_paid_line(gid, paid, remaining))

    # ---- printing ----

    def cmd_print_bill(self, bid):
        if bid not in self.market.bills:
            raise EngineError(f"no bill for {bid} (trip not closed)")
        return self._doc(printer.bill_lines(self.market.bills[bid]))

    def cmd_print_ledger(self, bid):
        if bid not in self.market.ledgers:
            raise EngineError(f"no deposit ledger for {bid}")
        return self._doc(printer.ledger_lines(self.market.ledgers[bid]))

    def cmd_print_statement(self, host_id):
        if host_id not in self.market.statements:
            raise EngineError(f"unknown host {host_id}")
        return self._doc(printer.statement_lines(self.market.statements[host_id]))