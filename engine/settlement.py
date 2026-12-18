"""Host settlement: commission, pass-throughs, host statements (BR-33 to BR-35).

Assumptions:
A-10 the commission tier uses completed trips BEFORE the trip being settled
     (exactly 10 completed trips -> 15%).
A-13 commission base = duration charge + excess km charge. Protection fee, late, fuel and
     damage are outside it.
A-26 pass-throughs use what the guest is liable for at close (late total, fuel, damage
     liability), whether or not the deposit fully covered it.
The protection fee is retained by the platform and is shown on the statement but never
added to the host payout.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .charges import ChargeBreakdown, protection_fee
from .models import Booking, Host
from .money import ZERO, money
from .pricing import PriceQuote

HANDLING_RATE = Decimal("0.05")


def commission_rate(completed_trips: int) -> Decimal:
    """BR-33: 20% under 10 completed trips, 15% for 10-49, 12% for 50+."""
    if completed_trips < 10:
        return Decimal("0.20")
    if completed_trips < 50:
        return Decimal("0.15")
    return Decimal("0.12")


@dataclass(frozen=True)
class TripSettlement:
    booking_id: str
    host_id: str
    trip_price: Decimal          # duration + excess km
    commission_rate: Decimal
    commission: Decimal
    late_pass: Decimal           # 100% to host (BR-34)
    fuel_pass: Decimal           # 100% to host (BR-34)
    damage_recovery: Decimal     # guest damage liability
    handling_fee: Decimal        # 5% of damage recovery (BR-35)
    protection_fee: Decimal      # platform keeps this; not in payout
    net_payout: Decimal


def settle_trip(host: Host, booking: Booking, quote: PriceQuote,
                charges: ChargeBreakdown,
                protection_base: Decimal | None = None) -> TripSettlement:
    """Split a closed trip between platform and host. Charges are already computed (BR-P2).
    Counts the trip as completed for the host once settled.

    `protection_base` is the price the protection fee was set on at booking (A-19);
    it defaults to the quote's duration charge. Pass it when the trip was extended,
    because the fee is fixed at booking and does not grow with extensions."""
    trip_price = money(quote.duration_charge + charges.excess_km)
    rate = commission_rate(host.completed_trips)                 # A-10: before this trip
    commission = money(trip_price * rate)
    handling = money(charges.damage_liability * HANDLING_RATE)
    base = quote.duration_charge if protection_base is None else protection_base
    fee = protection_fee(base) if booking.protection else ZERO
    payout = money(
        trip_price - commission
        + charges.late_total + charges.fuel
        + charges.damage_liability - handling
    )
    host.completed_trips += 1
    return TripSettlement(
        booking.booking_id, host.host_id, trip_price, rate, commission,
        charges.late_total, charges.fuel, money(charges.damage_liability), handling,
        fee, payout,
    )


@dataclass(frozen=True)
class HostAdjustment:
    booking_id: str
    reason: str
    amount: Decimal              # negative reduces the host's payout


@dataclass
class HostStatement:
    host_id: str
    trips: list[TripSettlement] = field(default_factory=list)
    adjustments: list[HostAdjustment] = field(default_factory=list)

    def add_trip(self, settlement: TripSettlement) -> None:
        if settlement.host_id != self.host_id:
            raise ValueError("settlement belongs to a different host")
        self.trips.append(settlement)

    def add_penalty(self, booking_id: str, amount: Decimal, reason: str = "HOST_CANCELLATION") -> None:
        """Late host cancellation penalty (BR-32), recorded as a negative adjustment."""
        self.adjustments.append(HostAdjustment(booking_id, reason, -money(amount)))

    @property
    def total_payout(self) -> Decimal:
        return money(sum((t.net_payout for t in self.trips), ZERO))

    @property
    def total_adjustments(self) -> Decimal:
        return money(sum((a.amount for a in self.adjustments), ZERO))

    @property
    def net_total(self) -> Decimal:
        return money(self.total_payout + self.total_adjustments)