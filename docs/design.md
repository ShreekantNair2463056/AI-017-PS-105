# Design Document: P2P Vehicle Sharing Pricing, Deposit and Settlement Engine

## 1. Scope
Command-file driven batch engine. No UI. In-memory state. Python 3.10+.
Money uses `decimal.Decimal`. Time uses `datetime`.

## 2. Precedence (BR-P)
- BR-P1 Booking order: eligibility -> availability -> pricing mode (hourly vs daily) -> multipliers -> allowance.
- BR-P2 Trip close: compute ALL charges first, then split commission.
- BR-P3 Deposit deduction order: late fee -> fuel -> excess km -> damage -> cancellation dues.

## 3. Business Rules

### Eligibility and availability
| ID | Rule | Edge case | Module |
|---|---|---|---|
| BR-01 | Guest age >= 21 for cars, >= 18 for bikes | age exactly 21 / 18 passes | eligibility |
| BR-02 | Licence must be valid through trip end + 1 day | licence expiring ON trip end date fails | eligibility |
| BR-03 | Trust score < 40 cannot book luxury segment | trust exactly 40 passes | eligibility |
| BR-04 | Guest with an open unpaid damage claim cannot book | claim cleared -> can book | eligibility |
| BR-05 | A vehicle cannot have overlapping bookings | back-to-back (end == next start) allowed [A-1] | availability |

### Pricing
| ID | Rule | Edge case | Module |
|---|---|---|---|
| BR-06 | Billed hours = ceil(duration / 1h); billed days = ceil(duration / 24h) | 24h01m -> 25 h, 2 days | pricing |
| BR-07 | Hourly cost = hourly rate x billed hours; weekend hours carry 1.2x | Fri 17:30 start | pricing |
| BR-08 | Daily cost = daily rate x billed days | | pricing |
| BR-09 | Mode: duration > 24h -> daily mandatory; otherwise cheaper of hourly vs daily | exactly 24h tie [A-3] | pricing |
| BR-10 | Weekend window = Fri 18:00 to Mon 06:00 | Fri 17:30 start: only post-18:00 hours get 1.2x [A-2] | pricing |
| BR-11 | Allowance: hourly 15 km x billed hours; daily 300 km x billed days | | pricing |
| BR-12 | Excess km rate/km: hatchback 8, sedan 12, SUV 12, luxury 20, bike 3 | | charges |
| BR-13 | Excess km charge = max(0, odometer diff - allowance) x rate | | charges |

### Deposit
| ID | Rule | Edge case | Module |
|---|---|---|---|
| BR-14 | Deposit: hatchback 3,000; sedan 5,000; SUV 8,000; luxury 20,000; bike 1,000 | | deposit |
| BR-15 | Trust score >= 80 pays 50% deposit | trust exactly 80 -> 50% | deposit |
| BR-16 | Deposit blocked at booking | | deposit |
| BR-17 | Deposit released 3 days after trip close if no claim open | claim open -> held | deposit |
| BR-18 | Deductions exceeding deposit -> excess raised as claim on guest; blocks future bookings | | deposit |

### Late return
| ID | Rule | Edge case | Module |
|---|---|---|---|
| BR-19 | Grace period 30 minutes | exactly 30 min late -> no charge [A-5] | charges |
| BR-20 | After grace: 1.5x hourly rate per started hour for first 3 hours, then 2x | | charges |
| BR-21 | Late beyond 6 hours: additional Rs 1,000 inconvenience fee to host | exactly 6h [A-6] | charges |

### Fuel
| ID | Rule | Edge case | Module |
|---|---|---|---|
| BR-22 | Shortfall measured in eighths of tank vs start level | bike 4/8 -> 3/8 = 1 eighth = Rs 150 | charges |
| BR-23 | Rs 600 per eighth for cars, Rs 150 for bikes | | charges |
| BR-24 | Surplus fuel is not refunded | | charges |

### Damage and protection
| ID | Rule | Edge case | Module |
|---|---|---|---|
| BR-25 | Host reports damage within 24h of trip end, with photo flag; otherwise not assessable | exactly 24h [A-7] | charges |
| BR-26 | Assessed amount per item from rate card | | charges |
| BR-27 | Protection fee = 8% of trip price, min Rs 150 | | charges |
| BR-28 | Without protection: liability capped at the deposit [A-8] | | charges |
| BR-29 | With protection: liability capped at Rs 1,500 per trip | damage 1,500 + halved deposit | charges |

### Cancellation
| ID | Rule | Edge case | Module |
|---|---|---|---|
| BR-30 | Guest cancels >48h before start: 100%; 24-48h: 75%; <24h: 50%; after start: 0% | exactly 48h / 24h [A-9] | cancellation |
| BR-31 | Host cancels >24h before start: 100% refund + Rs 500 credit to guest | | cancellation |
| BR-32 | Host cancels <24h: Rs 1,000 penalty to host and lower host rank | | cancellation |

### Settlement
| ID | Rule | Edge case | Module |
|---|---|---|---|
| BR-33 | Commission on trip price (duration + km): 20% if < 10 completed trips; 15% for 10-49; 12% for 50+ | exactly 10 -> 15% [A-10] | settlement |
| BR-34 | Late and fuel charges passed 100% to host | | settlement |
| BR-35 | Damage recovery passed to host minus 5% handling | | settlement |

### Extension
| ID | Rule | Edge case | Module |
|---|---|---|---|
| BR-36 | Extension allowed only if no booking on the vehicle starts within 2h of the new end | next booking exactly 2h later -> allowed [A-11] | availability |
| BR-37 | Extension hours priced at hourly rate; no weekend recomputation for already-elapsed hours | | pricing |

## 4. Assumptions and open questions (confirm with faculty where marked)
| ID | Question | Working default | Confirm? |
|---|---|---|---|
| A-1 | Is end == next start a conflict? | No conflict | Yes |
| A-2 | How is a partial hour classified as weekend/non-weekend? | Each billed hour classified by its start time | Yes |
| A-3 | Tie at exactly 24h when hourly == daily price: which allowance applies? | Hourly (first-named in spec) | Yes |
| A-4 | Does the weekend 1.2x apply to daily pricing? | Apply to the weekend hours' share only in hourly mode; daily uses flat daily rate | Yes |
| A-5 | Is the 30-minute grace inclusive? | Yes: late <= 30 min is free | Yes |
| A-6 | Is the Rs 1,000 fee at late > 6h or >= 6h? | Strictly > 6h | Yes |
| A-7 | Is 24h damage window inclusive? | Yes | Yes |
| A-8 | Liability cap when guest declined protection | Capped at deposit | Yes (spec wording unclear) |
| A-9 | Boundary of cancellation tiers (exactly 48h, 24h) | >48 strict; 24h<=x<=48h is 75% | Yes |
| A-10 | Completed trips count: does it include the trip being settled? | Count before this trip | Yes |
| A-11 | Gap of exactly 2h on extension | Allowed (restricted only if gap < 2h) | Yes |
| A-12 | Rounding | Round half up to 2 decimals per line item | Yes |
| A-13 | Is protection fee part of the commission base? | No | Yes |
| A-14 | Late "hourly rate": base or weekend-adjusted? | Base hourly rate | Yes |

## 5. Module map
| Module | Responsibility | BRs |
|---|---|---|
| models.py | dataclasses, enums, rate cards | all |
| registry.py | hosts, vehicles, guests | |
| eligibility.py | age, licence, trust, claims | BR-01..04 |
| availability.py | overlaps, extension gap | BR-05, BR-36 |
| pricing.py | mode selection, weekend split, allowance | BR-06..11, BR-37 |
| charges.py | excess km, late, fuel, damage, protection | BR-12,13,19..29 |
| deposit.py | block, deduct, release, claims | BR-14..18 |
| cancellation.py | refund tiers, host penalty | BR-30..32 |
| settlement.py | commission, host statements | BR-33..35 |
| commands.py | command parser and dispatcher | |
| printer.py | quotes, bills, ledgers, statements | |

## 6. Test plan
One table-driven test file per module. The eight mandatory edge cases from the brief
each get their own named test referencing the BR-ID.