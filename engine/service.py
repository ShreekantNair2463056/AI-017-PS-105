"""Marketplace: the in-memory state and the workflows that tie the rule modules together.

No parsing and no printing here. commands.py feeds it, printer.py shows its results.

Assumptions:
A-23 a cancelled booking settles its deposit with zero dues at the cancellation time, so the
     deposit is released on the same 3-day rule as a closed trip.
A-27 each extended hour adds 15 km to the allowance (extensions are priced hourly).
A-20 (release) a deposit is held back while the guest has any open claim.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal

from .availability import can_extend, is_available
from .cancellation import CancellationResult, CancelledBy, cancel_booking
from .charges import compute_trip_charges, protection_fee
from .deposit import (
    DepositLedger,
    DepositOutcome,
    Dues,
    block_deposit,
    deposit_amount,
    pay_claim,
    release_deposit,
    settle_deposit,
)
from .eligibility import check_eligibility
from .models import (
    EXCESS_KM_RATE,
    KM_PER_HOUR,
    Booking,
    BookingStatus,
    DamageItem,
    Guest,
    Host,
    PricingMode,
    Segment,
    TripReport,
    Vehicle,
    VehicleType,
)
from .money import ZERO, money
from .pricing import PriceQuote, extension_charge, quote_trip
from .settlement import HostStatement, settle_trip
from .timeutil import billed_hours

UNAVAILABLE = "UNAVAILABLE"


class EngineError(Exception):
    """A bad command (unknown id, wrong state). Business rejections are Rejection results."""


@dataclass(frozen=True)
class Rejection:
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class QuoteResult:
    guest_id: str
    vehicle_id: str
    start: datetime
    end: datetime
    quote: PriceQuote
    protection: bool
    protection_fee: Decimal
    deposit: Decimal


@dataclass(frozen=True)
class ExtensionResult:
    booking_id: str
    hours: int
    charge: Decimal
    new_end: datetime


@dataclass
class TripRecord:
    quote: PriceQuote                      # priced at booking
    protection_fee: Decimal                # fixed at booking (A-19)
    start_odometer: int | None = None
    start_fuel: int | None = None
    extensions: list[tuple[int, Decimal]] = field(default_factory=list)

    @property
    def extension_hours(self) -> int:
        return sum(h for h, _ in self.extensions)

    @property
    def extension_total(self) -> Decimal:
        return money(sum((c for _, c in self.extensions), ZERO))


@dataclass(frozen=True)
class Bill:
    booking_id: str
    guest_id: str
    vehicle_id: str
    mode: PricingMode
    duration_charge: Decimal
    extension_hours: int
    extension_charge: Decimal
    protection_fee: Decimal
    km_driven: int
    allowance_km: int
    excess_rate: Decimal
    excess_km_charge: Decimal
    late_hours: int
    late_charge: Decimal
    inconvenience_fee: Decimal
    fuel_short: int
    fuel_charge: Decimal
    damage_assessed: Decimal
    damage_liability: Decimal
    deposit_held: Decimal
    outcome: DepositOutcome
    release_date: datetime | None

    @property
    def total(self) -> Decimal:
        return money(
            self.duration_charge + self.extension_charge + self.protection_fee
            + self.excess_km_charge + self.late_charge + self.inconvenience_fee
            + self.fuel_charge + self.damage_liability
        )


class Marketplace:
    def __init__(self) -> None:
        self.hosts: dict[str, Host] = {}
        self.vehicles: dict[str, Vehicle] = {}
        self.guests: dict[str, Guest] = {}
        self.bookings: dict[str, Booking] = {}
        self.records: dict[str, TripRecord] = {}
        self.ledgers: dict[str, DepositLedger] = {}
        self.bills: dict[str, Bill] = {}
        self.statements: dict[str, HostStatement] = {}
        self.credits: dict[str, Decimal] = {}          # Rs 500 host-cancellation credits

    # ---- lookups ----

    def _host(self, host_id: str) -> Host:
        try:
            return self.hosts[host_id]
        except KeyError:
            raise EngineError(f"unknown host {host_id}") from None

    def _vehicle(self, vehicle_id: str) -> Vehicle:
        try:
            return self.vehicles[vehicle_id]
        except KeyError:
            raise EngineError(f"unknown vehicle {vehicle_id}") from None

    def _guest(self, guest_id: str) -> Guest:
        try:
            return self.guests[guest_id]
        except KeyError:
            raise EngineError(f"unknown guest {guest_id}") from None

    def _booking(self, booking_id: str) -> Booking:
        try:
            return self.bookings[booking_id]
        except KeyError:
            raise EngineError(f"unknown booking {booking_id}") from None

    # ---- registration ----

    def register_host(self, host_id: str, name: str = "") -> Host:
        if host_id in self.hosts:
            raise EngineError(f"host {host_id} already registered")
        host = Host(host_id, name)
        self.hosts[host_id] = host
        self.statements[host_id] = HostStatement(host_id)
        return host

    def register_vehicle(self, vehicle_id: str, host_id: str, vtype: VehicleType,
                         segment: Segment, hourly_rate, daily_rate, home_city: str = "") -> Vehicle:
        self._host(host_id)
        if vehicle_id in self.vehicles:
            raise EngineError(f"vehicle {vehicle_id} already registered")
        vehicle = Vehicle(vehicle_id, host_id, vtype, segment, hourly_rate, daily_rate, home_city)
        self.vehicles[vehicle_id] = vehicle
        return vehicle

    def register_guest(self, guest_id: str, name: str, age: int, licence_valid_till,
                       trust_score: int) -> Guest:
        if guest_id in self.guests:
            raise EngineError(f"guest {guest_id} already registered")
        guest = Guest(guest_id, name, age, licence_valid_till, trust_score)
        self.guests[guest_id] = guest
        return guest

    # ---- quote and book ----

    def _screen(self, guest: Guest, vehicle: Vehicle, start: datetime, end: datetime) -> tuple[str, ...]:
        """BR-P1: eligibility first, then availability. Stops at the first failing stage."""
        elig = check_eligibility(guest, vehicle, end)
        if not elig.ok:
            return elig.reasons
        if not is_available(vehicle.vehicle_id, start, end, self.bookings.values()):
            return (UNAVAILABLE,)
        return ()

    def quote(self, guest_id: str, vehicle_id: str, start: datetime, end: datetime,
              protection: bool = False) -> QuoteResult | Rejection:
        guest, vehicle = self._guest(guest_id), self._vehicle(vehicle_id)
        if end <= start:
            raise ValueError("end must be after start")
        reasons = self._screen(guest, vehicle, start, end)
        if reasons:
            return Rejection(reasons)
        q = quote_trip(vehicle, start, end)
        fee = protection_fee(q.duration_charge) if protection else ZERO
        return QuoteResult(guest_id, vehicle_id, start, end, q, protection, fee,
                           deposit_amount(vehicle, guest))

    def book(self, booking_id: str, guest_id: str, vehicle_id: str, start: datetime,
             end: datetime, protection: bool = False) -> Booking | Rejection:
        if booking_id in self.bookings:
            raise EngineError(f"booking {booking_id} already exists")
        result = self.quote(guest_id, vehicle_id, start, end, protection)
        if isinstance(result, Rejection):
            return result
        guest, vehicle = self._guest(guest_id), self._vehicle(vehicle_id)
        booking = Booking(booking_id, guest_id, vehicle_id, start, end, protection,
                          mode=result.quote.mode)
        self.bookings[booking_id] = booking
        self.records[booking_id] = TripRecord(result.quote, result.protection_fee)
        self.ledgers[booking_id] = block_deposit(booking, vehicle, guest)
        return booking

    # ---- trip lifecycle ----

    def start_trip(self, booking_id: str, odometer: int, fuel: int) -> Booking:
        booking = self._booking(booking_id)
        if booking.status is not BookingStatus.CONFIRMED:
            raise EngineError(f"booking {booking_id} is {booking.status.value}, cannot start")
        if not 0 <= fuel <= 8:
            raise ValueError("fuel level must be 0..8 eighths")
        rec = self.records[booking_id]
        rec.start_odometer, rec.start_fuel = odometer, fuel
        booking.status = BookingStatus.ACTIVE
        return booking

    def extend(self, booking_id: str, new_end: datetime) -> ExtensionResult | Rejection:
        booking = self._booking(booking_id)
        if booking.status is not BookingStatus.ACTIVE:
            raise EngineError(f"booking {booking_id} is {booking.status.value}, cannot extend")
        if not can_extend(booking, new_end, self.bookings.values()):
            return Rejection(("EXTENSION_BLOCKED",))
        vehicle = self._vehicle(booking.vehicle_id)
        hours = billed_hours(booking.end, new_end)
        charge = extension_charge(vehicle, booking.end, new_end)
        booking.end = new_end
        self.records[booking_id].extensions.append((hours, charge))
        return ExtensionResult(booking_id, hours, charge, new_end)

    def end_trip(self, booking_id: str, end_odometer: int, end_fuel: int,
                 actual_return: datetime, damages: list[DamageItem] | None = None) -> Bill:
        booking = self._booking(booking_id)
        if booking.status is not BookingStatus.ACTIVE:
            raise EngineError(f"booking {booking_id} is {booking.status.value}, cannot end")
        rec = self.records[booking_id]
        vehicle = self._vehicle(booking.vehicle_id)
        guest = self._guest(booking.guest_id)
        host = self._host(vehicle.host_id)
        ledger = self.ledgers[booking_id]

        # Build and validate everything before changing any state.
        report = TripReport(booking_id, rec.start_odometer, end_odometer, rec.start_fuel,
                            end_fuel, actual_return, list(damages or []))
        quote = replace(
            rec.quote,
            duration_charge=money(rec.quote.duration_charge + rec.extension_total),
            allowance_km=rec.quote.allowance_km + KM_PER_HOUR * rec.extension_hours,   # A-27
        )
        charges = compute_trip_charges(vehicle, booking, quote, report, ledger.amount)

        outcome = settle_deposit(ledger, guest, Dues.from_charges(charges), actual_return)
        settlement = settle_trip(host, booking, quote, charges,
                                 protection_base=rec.quote.duration_charge)
        self.statements[host.host_id].add_trip(settlement)
        booking.status = BookingStatus.CLOSED

        bill = Bill(
            booking_id=booking_id, guest_id=guest.guest_id, vehicle_id=vehicle.vehicle_id,
            mode=rec.quote.mode,
            duration_charge=rec.quote.duration_charge,
            extension_hours=rec.extension_hours, extension_charge=rec.extension_total,
            protection_fee=rec.protection_fee if booking.protection else ZERO,
            km_driven=report.km_driven, allowance_km=quote.allowance_km,
            excess_rate=EXCESS_KM_RATE[vehicle.segment], excess_km_charge=charges.excess_km,
            late_hours=charges.late.started_hours, late_charge=charges.late.charge,
            inconvenience_fee=charges.late.inconvenience_fee,
            fuel_short=max(0, rec.start_fuel - end_fuel), fuel_charge=charges.fuel,
            damage_assessed=charges.damage_assessed, damage_liability=charges.damage_liability,
            deposit_held=ledger.amount, outcome=outcome, release_date=ledger.release_date,
        )
        self.bills[booking_id] = bill
        return bill

    def cancel(self, booking_id: str, by: CancelledBy, now: datetime) -> CancellationResult:
        booking = self._booking(booking_id)
        vehicle = self._vehicle(booking.vehicle_id)
        guest = self._guest(booking.guest_id)
        host = self._host(vehicle.host_id)
        price = self.records[booking_id].quote.duration_charge
        result = cancel_booking(booking, by, price, now, host)
        if result.host_penalty > 0:
            self.statements[host.host_id].add_penalty(booking_id, result.host_penalty)
        if result.guest_credit > 0:
            self.credits[guest.guest_id] = money(
                self.credits.get(guest.guest_id, ZERO) + result.guest_credit)
        settle_deposit(self.ledgers[booking_id], guest, Dues(), now)               # A-23
        return result

    # ---- deposits and claims ----

    def release(self, booking_id: str, now: datetime) -> Decimal:
        self._booking(booking_id)
        ledger = self.ledgers[booking_id]
        guest = self._guest(ledger.guest_id)
        return release_deposit(ledger, now, claim_open=guest.has_open_claim())

    def release_due(self, now: datetime) -> list[tuple[str, Decimal]]:
        released = []
        for booking_id in list(self.ledgers):
            amount = self.release(booking_id, now)
            if amount > 0:
                released.append((booking_id, amount))
        return released

    def pay_claim(self, guest_id: str, amount) -> tuple[Decimal, Decimal]:
        """Returns (amount applied, claim still open)."""
        guest = self._guest(guest_id)
        paid = pay_claim(guest, money(amount))
        return paid, guest.open_claim