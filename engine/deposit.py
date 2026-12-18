"""Security deposit: block, deduct in order, raise shortfall claim, release.

Rules implemented: BR-14 to BR-18 and BR-P3.
Deduction order (BR-P3): late fee -> fuel -> excess km -> damage -> cancellation dues.
Each due is taken from what is left of the deposit; whatever cannot be covered is
raised as a claim on the guest (BR-18), which blocks future bookings (BR-04).

Assumptions: A-12 (round per amount),
A-20 (release is due at close + 3 days inclusive; the caller says whether a claim is open).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum

from .charges import ChargeBreakdown
from .models import DEPOSIT, Booking, Guest, Vehicle
from .money import ZERO, money

HALF_DEPOSIT_TRUST = 80
HALF = Decimal("0.5")
RELEASE_AFTER = timedelta(days=3)


class EntryType(str, Enum):
    BLOCK = "BLOCK"
    LATE = "LATE"
    FUEL = "FUEL"
    EXCESS_KM = "EXCESS_KM"
    DAMAGE = "DAMAGE"
    CANCELLATION = "CANCELLATION"
    CLAIM = "CLAIM"
    REFUND = "REFUND"


# BR-P3: the order in which dues are taken from the deposit.
DEDUCTION_ORDER = (
    EntryType.LATE,
    EntryType.FUEL,
    EntryType.EXCESS_KM,
    EntryType.DAMAGE,
    EntryType.CANCELLATION,
)


@dataclass(frozen=True)
class LedgerEntry:
    kind: EntryType
    amount: Decimal
    at: datetime | None = None


@dataclass(frozen=True)
class Dues:
    """What the guest owes at trip close, per category."""
    late: Decimal = ZERO
    fuel: Decimal = ZERO
    excess_km: Decimal = ZERO
    damage: Decimal = ZERO
    cancellation: Decimal = ZERO

    def by_kind(self) -> dict[EntryType, Decimal]:
        return {
            EntryType.LATE: self.late,
            EntryType.FUEL: self.fuel,
            EntryType.EXCESS_KM: self.excess_km,
            EntryType.DAMAGE: self.damage,
            EntryType.CANCELLATION: self.cancellation,
        }

    @classmethod
    def from_charges(cls, c: ChargeBreakdown, cancellation: Decimal = ZERO) -> "Dues":
        return cls(late=c.late_total, fuel=c.fuel, excess_km=c.excess_km,
                   damage=c.damage_liability, cancellation=money(cancellation))


@dataclass
class DepositLedger:
    booking_id: str
    guest_id: str
    amount: Decimal                          # deposit blocked at booking
    entries: list[LedgerEntry] = field(default_factory=list)
    closed_at: datetime | None = None
    claim: Decimal = ZERO                    # shortfall raised on the guest for this trip
    released: bool = False

    @property
    def deducted(self) -> Decimal:
        return sum((e.amount for e in self.entries if e.kind in DEDUCTION_ORDER), ZERO)

    @property
    def refunded(self) -> Decimal:
        return sum((e.amount for e in self.entries if e.kind is EntryType.REFUND), ZERO)

    @property
    def balance(self) -> Decimal:
        """Deposit still held."""
        return money(self.amount - self.deducted - self.refunded)

    @property
    def release_date(self) -> datetime | None:
        return None if self.closed_at is None else self.closed_at + RELEASE_AFTER


@dataclass(frozen=True)
class DepositOutcome:
    deducted: dict[EntryType, Decimal]       # what the deposit covered, per category
    unpaid: dict[EntryType, Decimal]         # what it could not cover, per category
    shortfall: Decimal                       # total raised as a claim on the guest
    balance: Decimal                         # deposit left to refund after the hold period


# --- Amount and blocking (BR-14 to BR-16) ----------------------------------

def deposit_amount(vehicle: Vehicle, guest: Guest) -> Decimal:
    base = DEPOSIT[vehicle.segment]
    if guest.trust_score >= HALF_DEPOSIT_TRUST:          # BR-15, exactly 80 -> half
        base = base * HALF
    return money(base)


def block_deposit(booking: Booking, vehicle: Vehicle, guest: Guest,
                  at: datetime | None = None) -> DepositLedger:
    amount = deposit_amount(vehicle, guest)
    booking.deposit_blocked = amount
    ledger = DepositLedger(booking.booking_id, guest.guest_id, amount)
    ledger.entries.append(LedgerEntry(EntryType.BLOCK, amount, at))
    return ledger


# --- Deductions and shortfall (BR-18, BR-P3) -------------------------------

def settle_deposit(ledger: DepositLedger, guest: Guest, dues: Dues,
                   closed_at: datetime) -> DepositOutcome:
    if ledger.closed_at is not None:
        raise ValueError(f"deposit for {ledger.booking_id} is already settled")

    remaining = ledger.balance
    deducted: dict[EntryType, Decimal] = {}
    unpaid: dict[EntryType, Decimal] = {}
    owed = dues.by_kind()

    for kind in DEDUCTION_ORDER:
        due = money(owed[kind])
        take = min(due, remaining)
        deducted[kind] = take
        unpaid[kind] = money(due - take)
        remaining = money(remaining - take)
        if take > 0:
            ledger.entries.append(LedgerEntry(kind, take, closed_at))

    shortfall = money(sum(unpaid.values(), ZERO))
    if shortfall > 0:
        guest.open_claim = money(guest.open_claim + shortfall)   # blocks bookings, BR-04
        ledger.claim = money(ledger.claim + shortfall)
        ledger.entries.append(LedgerEntry(EntryType.CLAIM, shortfall, closed_at))

    ledger.closed_at = closed_at
    return DepositOutcome(deducted, unpaid, shortfall, ledger.balance)


# --- Release (BR-17) -------------------------------------------------------

def release_deposit(ledger: DepositLedger, now: datetime, claim_open: bool = False) -> Decimal:
    """Release what is left of the deposit 3 days after trip close, if no claim is open.
    Returns the amount refunded (zero if it is not yet due or a claim is open)."""
    if ledger.closed_at is None or ledger.released:
        return ZERO
    if now < ledger.release_date or claim_open or ledger.claim > 0:
        return ZERO
    amount = ledger.balance
    if amount > 0:
        ledger.entries.append(LedgerEntry(EntryType.REFUND, amount, now))
    ledger.released = True
    return amount


def pay_claim(guest: Guest, amount: Decimal) -> Decimal:
    """Guest pays down an open claim; once it reaches zero the guest can book again."""
    paid = min(money(amount), guest.open_claim)
    guest.open_claim = money(guest.open_claim - paid)
    return paid