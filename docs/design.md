# Design Document: P2P Vehicle Sharing Trip Pricing, Deposit and Owner Settlement Engine

Version 2 (rule engine complete, command format provisional until the Week 2 sample files)
Language: Python 3.10+ (fixed in Week 1). Owner of every module: Shreekant Nair (solo).

## 1. Scope
A command-file driven batch engine. It registers hosts, vehicles and guests; quotes and books
trips; processes trip start, extension, end and cancellation; computes the final bill, deposit
deductions and refund; settles hosts; and prints quotes, bills, deposit ledgers and host
statements. No UI and no database; all state is in memory.

Money is `decimal.Decimal`, never float (floats are rejected at the boundary). Every line item is
rounded half-up to 2 decimals (A-12). Times are naive `datetime` values in one local zone.

## 2. Architecture

```
commands.py  --parses-->  service.py (Marketplace)  --uses-->  rule modules
printer.py   <--reads---  service.py results                  models, money, timeutil
main.py      --runs-->    commands.CommandRunner
```

| Module | Responsibility | BRs |
|---|---|---|
| money.py | Decimal helpers, half-up rounding, formatting | A-12 |
| timeutil.py | billed hours/days, weekend window, weekend hour count | BR-06, BR-10 |
| models.py | enums, rate tables, Host/Vehicle/Guest/Booking/TripReport/DamageItem | BR-01, 11, 12, 14, 23 |
| eligibility.py | age, licence, trust vs luxury, open claim | BR-01 to BR-04 |
| availability.py | overlap check, extension gap | BR-05, BR-36 |
| pricing.py | hourly vs daily, weekend multiplier, allowance, extension price | BR-06 to BR-11, BR-37 |
| charges.py | excess km, late, fuel, damage, protection fee | BR-12, 13, 19 to 29 |
| deposit.py | amount, blocking, ordered deduction, shortfall claim, release | BR-14 to BR-18, BR-P3 |
| cancellation.py | guest refund tiers, host credit and penalty | BR-30 to BR-32 |
| settlement.py | commission tiers, pass-throughs, host statement | BR-33 to BR-35 |
| service.py | state and workflows that tie the rules together | BR-P1, BR-P2 |
| commands.py | command-file parser and dispatcher (format only) | |
| printer.py | all text layout (quote, bill, ledger, statement, event lines) | |

Design principles:
- Rule modules are pure functions of their inputs, so each is unit-tested on its own.
- Parsing (`commands.py`) and layout (`printer.py`) are isolated, so a format change touches
  only those two files.
- `service.py` validates everything before it changes any state.

## 3. Precedence
- BR-P1 Booking order: eligibility, then availability, then pricing mode (hourly vs daily),
  then multipliers, then allowance. The engine stops at the first failing stage.
- BR-P2 Trip close: all charges are computed first, then the deposit deduction, then the
  commission split.
- BR-P3 Deposit deduction order: late fee, fuel, excess km, damage, cancellation dues.

## 4. Business rules

### Eligibility and availability
| ID | Rule | Edge case | Module | Tests |
|---|---|---|---|---|
| BR-01 | Age at least 21 for cars, 18 for bikes | exactly 21 / 18 passes | eligibility | test_eligibility |
| BR-02 | Licence valid through trip end + 1 day | expires on trip end date: fails | eligibility | test_eligibility, test_commands |
| BR-03 | Trust below 40 cannot book luxury | exactly 40 passes | eligibility | test_eligibility |
| BR-04 | Open unpaid damage claim blocks booking | paid claim unblocks | eligibility, deposit | test_eligibility, test_deposit |
| BR-05 | No overlapping bookings on a vehicle | end equals next start is allowed (A-1) | availability | test_availability |

### Pricing
| ID | Rule | Edge case | Module | Tests |
|---|---|---|---|---|
| BR-06 | Billed hours = ceil(duration / 1 h); billed days = ceil(duration / 24 h) | 24h01m = 25 h, 2 d | timeutil | test_timeutil |
| BR-07 | Hourly cost = sum over billed hours of rate, x1.2 for weekend hours | Friday 17:30 start | pricing | test_pricing |
| BR-08 | Daily cost = daily rate x billed days | | pricing | test_pricing |
| BR-09 | Over 24 h: daily is mandatory. Otherwise the cheaper mode wins | exactly 24 h tie (A-3) | pricing | test_pricing |
| BR-10 | Weekend window is Fri 18:00 (inclusive) to Mon 06:00 (exclusive) | boundaries 17:59/18:00, 05:59/06:00 | timeutil | test_timeutil |
| BR-11 | Allowance: 15 km per billed hour, or 300 km per billed day | tie gives 360 km | pricing | test_pricing |
| BR-12 | Excess km rate: hatchback 8, sedan 12, SUV 12, luxury 20, bike 3 | | charges | test_charges |
| BR-13 | Excess km charge = max(0, km driven - allowance) x rate | | charges | test_charges |

### Deposit
| ID | Rule | Edge case | Module | Tests |
|---|---|---|---|---|
| BR-14 | Hatchback 3,000; sedan 5,000; SUV 8,000; luxury 20,000; bike 1,000 | | deposit | test_deposit |
| BR-15 | Trust 80 or more pays 50% | exactly 80 is halved | deposit | test_deposit |
| BR-16 | Deposit is blocked at booking | | deposit | test_deposit |
| BR-17 | Released 3 days after trip close if no claim is open | exactly 3 days releases | deposit | test_deposit |
| BR-18 | Dues above the deposit become a claim on the guest, which blocks bookings | | deposit | test_deposit |

### Late return
| ID | Rule | Edge case | Module | Tests |
|---|---|---|---|---|
| BR-19 | Grace 30 minutes | exactly 30 minutes is free (A-5) | charges | test_charges |
| BR-20 | After grace: 1.5x hourly per started hour for the first 3 hours, then 2x | 31 min = 1 h; 3 h 01 = 4 h | charges | test_charges |
| BR-21 | Late beyond 6 h adds Rs 1,000 to the host | exactly 6 h: no fee (A-6) | charges | test_charges |

### Fuel
| ID | Rule | Edge case | Module | Tests |
|---|---|---|---|---|
| BR-22 | Shortfall measured in eighths of a tank against the start level | bike 4/8 to 3/8 | charges | test_charges |
| BR-23 | Rs 600 per eighth for cars, Rs 150 for bikes | | charges | test_charges |
| BR-24 | Surplus fuel is not refunded | | charges | test_charges |

### Damage and protection
| ID | Rule | Edge case | Module | Tests |
|---|---|---|---|---|
| BR-25 | Host reports within 24 h of trip end, with a photo flag | exactly 24 h counts (A-7) | charges | test_charges, test_commands |
| BR-26 | Assessed amount per item comes from the rate card | | charges | test_charges |
| BR-27 | Protection fee = 8% of trip price, minimum Rs 150 | 8% exactly 150 | charges | test_charges |
| BR-28 | Without protection, liability is capped at the deposit (A-8) | | charges | test_charges |
| BR-29 | With protection, liability is capped at Rs 1,500 per trip | 1,500 damage, halved deposit | charges | test_charges, test_deposit |

### Cancellation
| ID | Rule | Edge case | Module | Tests |
|---|---|---|---|---|
| BR-30 | Guest: over 48 h 100%; 24 to 48 h 75%; under 24 h 50%; after start 0% | exactly 48 h and 24 h (A-9) | cancellation | test_cancellation |
| BR-31 | Host cancels over 24 h before: 100% refund plus Rs 500 credit | | cancellation | test_cancellation |
| BR-32 | Host cancels under 24 h: also Rs 1,000 penalty and lower rank | exactly 24 h is not late (A-21) | cancellation | test_cancellation |

### Settlement
| ID | Rule | Edge case | Module | Tests |
|---|---|---|---|---|
| BR-33 | Commission on duration + km: 20% under 10 trips, 15% for 10 to 49, 12% for 50+ | exactly 10 trips gets 15% (A-10) | settlement | test_settlement, test_commands |
| BR-34 | Late and fuel charges pass 100% to the host | | settlement | test_settlement |
| BR-35 | Damage recovery passes to the host minus 5% handling | | settlement | test_settlement |

### Extension
| ID | Rule | Edge case | Module | Tests |
|---|---|---|---|---|
| BR-36 | Extend a running trip only if no booking starts within 2 h of the new end | gap of exactly 2 h is allowed (A-11) | availability | test_availability, test_commands |
| BR-37 | Extension priced hourly; elapsed hours are not repriced | extension across Friday 18:00 (A-15) | pricing | test_pricing |

## 5. Assumptions
Status: **Accepted** = confirmed as the working default. **Proposed** = chosen by me while
building, still to be confirmed. **Ask** marks the ones that change printed numbers most.

| ID | Question | Default | Status |
|---|---|---|---|
| A-1 | Is end equal to next start a conflict? | No conflict | Accepted |
| A-2 | How is a partial hour classified as weekend? | Each billed hour by its start time | Accepted |
| A-3 | Tie at exactly 24 h: which mode and allowance? | Hourly (360 km) | Accepted, Ask |
| A-4 | Does the weekend 1.2x apply in daily mode? | No, daily is a flat rate | Accepted, Ask |
| A-5 | Is the 30-minute grace inclusive? | Yes | Accepted |
| A-6 | Is the Rs 1,000 fee at over 6 h or 6 h and above? | Strictly over 6 h | Accepted |
| A-7 | Is the 24 h damage window inclusive? | Yes | Accepted |
| A-8 | Liability cap when protection is declined | The deposit | Accepted, Ask (spec wording unclear) |
| A-9 | Cancellation tier boundaries | Over 48 h is 100%; 24 h to 48 h inclusive is 75% | Accepted |
| A-10 | Does the completed-trip count include the trip being settled? | No, count before it | Accepted |
| A-11 | Extension gap of exactly 2 h | Allowed | Accepted |
| A-12 | Rounding | Half up, 2 decimals, per line item | Accepted, Ask |
| A-13 | Is the protection fee in the commission base? | No | Accepted |
| A-14 | Late fee uses base or weekend-adjusted hourly rate? | Base rate | Accepted |
| A-15 | Do extension hours get the weekend multiplier? | Yes, by their own clock time | Proposed |
| A-16 | Late hours counted from scheduled end or from end of grace? | Scheduled end (grace is only a threshold) | Proposed, Ask |
| A-17 | Where does the Rs 1,000 inconvenience fee sit in the deduction order? | In the late-fee bucket | Proposed |
| A-18 | Damage item with no report time | Treated as reported in time | Proposed |
| A-19 | Base for the 8% protection fee | Duration charge at booking (not extensions, not km) | Proposed, Ask |
| A-20 | Deposit release | At close + 3 days inclusive, held while the guest has any open claim | Proposed |
| A-21 | Host cancels exactly 24 h before start | Not late | Proposed |
| A-22 | Refund base on cancellation | Trip price only, protection fee excluded | Proposed |
| A-23 | Deposit on cancellation, and "cancellation dues" in the deduction order | Settled with zero dues at cancel time, released 3 days later. No command supplies cancellation dues yet | Proposed, Ask |
| A-24 | Host cancels after the start time | Treated as late (penalty and rank drop) | Proposed |
| A-25 | What "lowers host rank" means | rank decreases by 1 | Proposed |
| A-26 | Host pass-throughs when the deposit does not cover everything | Paid on what the guest is liable for, collected or not | Proposed, Ask |
| A-27 | Km allowance for extended hours | 15 km per extended hour | Proposed |

## 6. Edge-case traceability (the eight mandatory cases)
| # | Case | Unit test | End-to-end test (through commands) |
|---|---|---|---|
| 1 | Exactly 24 h, hourly vs daily tie | test_pricing::test_exactly_24h_tie_goes_hourly | test_commands::test_exactly_24h_trip_tie_goes_hourly |
| 2 | Returned exactly 30 min late | test_charges::test_exactly_30_min_late_is_free | test_commands::test_return_30_minutes_late |
| 3 | Bike fuel 3/8 from 4/8 | test_charges::test_bike_fuel_3_of_8_from_4_of_8 | test_commands::test_bike_fuel_3_of_8_from_4_of_8 |
| 4 | Rs 1,500 damage, protection, halved deposit | test_deposit::test_protected_1500_damage_with_halved_sedan_deposit | test_commands::test_protected_1500_damage_with_trust_halved_deposit |
| 5 | Extension, next booking in exactly 2 h | test_availability::test_extend_next_booking_exactly_two_hours_after_new_end_allowed | test_commands::test_extension_when_next_booking_starts_in_exactly_2_hours |
| 6 | Weekend multiplier, Friday 17:30 start | test_pricing::test_friday_1730_start_only_post_1800_hours_weekend | test_commands::test_weekend_multiplier_on_friday_1730_start |
| 7 | Host with exactly 10 completed trips | test_settlement::test_commission_tiers | test_commands::test_host_with_exactly_10_completed_trips_gets_15_percent |
| 8 | Licence expiring on trip end date | test_eligibility::test_licence_expiring_on_trip_end_date_fails | test_commands::test_licence_expiring_on_trip_end_date_is_rejected |

## 7. Viva notes

**Hourly vs daily (BR-09).** Both prices are always computed. If the real duration is over 24 h,
daily is mandatory, even when hourly would be cheaper. Up to and including exactly 24 h, the
cheaper price wins, and an exact tie goes to hourly. The mode also fixes the allowance:
15 km per billed hour or 300 km per billed day. Weekend hours carry the 1.2x multiplier only
inside the hourly calculation, and each billed hour is classified by its own start time.

**Deposit deduction order (BR-P3, BR-18).** The dues are taken from the deposit in a fixed order:
late fee, fuel, excess km, damage, cancellation dues. Each takes the smaller of what is owed and
what is left. Whatever the deposit cannot cover is totalled and raised as a claim on the guest,
which blocks their next booking until it is paid. Because the earlier categories are paid first,
the shortfall always falls on the later ones (damage and cancellation dues).
Worked example: deposit 3,000, dues late 1,000, fuel 1,200, excess km 600, damage 1,500,
cancellation 300. The first three are covered (2,800), damage gets 200, and 1,600 becomes a claim.

## 8. Command file format (provisional)
One command per line, fields separated by `|`, `#` starts a comment. Datetimes are ISO
(`2026-12-21T10:00`), flags are Y/N. Registration commands print nothing; QUOTE, PRINT_BILL,
PRINT_LEDGER and PRINT_STATEMENT print documents; other commands print an event line unless
`--quiet` is used.

```
REGISTER_HOST|host|name
REGISTER_VEHICLE|vehicle|host|CAR/BIKE|segment|hourly|daily|city
REGISTER_GUEST|guest|name|age|licence_valid_till|trust
QUOTE|guest|vehicle|start|end[|protection]
BOOK|booking|guest|vehicle|start|end[|protection]
START_TRIP|booking|odometer|fuel_eighths
EXTEND|booking|new_end
END_TRIP|booking|odometer|fuel_eighths|return_time[|damages]     damages = item/amount/photo[/reported_at];...
CANCEL|booking|GUEST or HOST|time
RELEASE|booking|time        RELEASE_DUE|time        PAY_CLAIM|guest|amount
PRINT_BILL|booking          PRINT_LEDGER|booking    PRINT_STATEMENT|host
```

## 9. Testing
- 170 automated tests (`python -m pytest -q`): unit tests per module, the eight edge cases both
  directly and through the command path, parser error handling, and a golden-output test that
  runs `data/sample_commands.txt` and compares it with `data/sample_expected.txt`.
- The golden file was checked by hand against the rules before it was saved.
- Passing tests show the engine agrees with the assumptions above. Agreement with the faculty's
  expected outputs can only be checked once the Week 2 files arrive.

## 10. Open questions for the faculty
1. Weekend 1.2x: does it apply to the daily rate? (A-4)
2. Damage cap wording when protection is declined. (A-8)
3. Exactly 24 h tie: hourly or daily allowance? (A-3)
4. Late hours: counted from the scheduled end or from the end of the 30-minute grace? (A-16)
5. Protection fee: is the 8% on the duration charge at booking, or on duration plus km? (A-19)
6. Cancellation: when do "cancellation dues" arise, and what happens to the deposit? (A-23)
7. Does a host get paid for damage the guest has not yet paid? (A-26)
8. Rounding: per line item or on totals, and paise or whole rupees? (A-12)
9. Do extended hours add to the km allowance? (A-27)

## 11. Plan after the sample files arrive
1. Read the real vehicle, guest, booking and trip-report formats; adapt `commands.py`.
2. Match the print layouts of the 30 visible expected outputs; adapt `printer.py`.
3. Add each visible expected output as a golden test and fix any rule that differs.
4. Update the assumptions table with the faculty's answers.
5. Rehearse the two viva explanations in section 7 and trace one trip end to end.
6. Optional stretch goals: one-way multi-city trips with a Rs 2/km relocation surcharge, and
   host pricing suggestions from 7-day utilisation.