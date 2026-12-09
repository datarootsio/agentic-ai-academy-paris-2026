# Loyalty-rate bonus

Product decisions implemented in the completed Saving Streak project.

## Problem

Base points reward the moment of saving, not the act of keeping money saved. A customer who leaves a
deposit untouched for years earns nothing more than one who withdraws it the next day.

## Rule (spec, extensions and D19–D28)

A 10% bonus on a deposit's base points, paid once for every full 12 months that specific deposit
stays untouched. Each deposit lot runs its own recurring 12-month clock. Withdrawing before an
anniversary forfeits that year's bonus on what was withdrawn; bonuses already paid stand. A
withdrawal consumes the oldest deposit lots first and splits a lot it only partly covers.

## What the starter already has

Deposit lots with a recurring anniversary (`deposits.anniversary_after`, D22, D27), withdrawals that
consume lots oldest first and split them (D8, D25), an injected clock, and a daily sweep with a
marked place for vesting (D20, D21). The interview is about what the spec still leaves open.

## Decisions

| # | Question | Decision | Why |
| --- | --- | --- | --- |
| 1 | What is "base points" for a surviving portion? | `floor(surviving euros)`, then 10%, floored. €69.50 left → 69 → **6** points. | D4 and D24: points are whole, always floored. |
| 2 | Does it compound? | **No.** Every year pays 10% of base again. | D23. |
| 3 | When is a bonus *earned*? | At the anniversary **instant** (deposit time of day, Brussels). The sweep that runs after it writes the bonus, dated at the anniversary. | Same rule as expiry (D18): the clock decides, the sweep only writes it down. |
| 4 | A withdrawal on the anniversary day, before the 03:00 sweep has written the bonus? | If the withdrawal lands **after** the anniversary instant, that year's bonus is already earned and still vests. A withdrawal exactly at the instant also preserves the completed year. Before it, the withdrawn portion forfeits that year. | Follows from 3. A late sweep must not cost the customer a bonus. |
| 5 | Which night's sweep pays a 10:30 anniversary? | The **next** night's (03:00 the following day). | The 03:00 sweep on the anniversary day runs before 10:30. |
| 6 | Can a bonus be paid twice? | **No.** At most one bonus per (deposit lot, anniversary). Re-running or catching up a date writes nothing new. | D20, T6. |
| 7 | A lot that vests 0 (€7.00)? | Nothing is written. | D24. A 0-point "bonus" row is noise. |
| 8 | How much is forfeited by a partial withdrawal? | What the lot would have vested before the withdrawal **minus** what it will vest after. €100 → €69.50 forfeits 10 − 6 = **4**, not 10% of €30.50 = 3. | The customer's figures must add up. |
| 9 | How is a forfeiture recorded (D28)? | **Derived, not stored.** History shows a 0-point "bonus forfeited" movement worked out from the replay, like a pending expiry. **Amends D28.** | A later deposit reversal can change which lot a withdrawal hit (see the `deposits.py` docstring). Storing the conclusion would freeze a wrong one. |
| 10 | A deposit reversed **after** its bonus vested? | The reversal claws back the base points **and every bonus that lot vested**. The balance may go negative (D11). | D26 protects bonuses from *withdrawals*. Money that never arrived earned nothing. |
| 11 | When does a bonus points lot expire? | 12 months after its vesting date (D19). On a night where one vests and another expires, vest first (D21). | Stated in the spec. |
| 12 | How does the customer see it? | History: "Loyalty bonus" and "Bonus forfeited" movements. Deposit lots page: the points each lot will vest at its next anniversary. | User stories 26 and 28. The UI renders what the seam returns. |

## Rollout

New deposits qualify from their first anniversary. When upgrading an existing database, earlier deposits keep their original terms and their place in the withdrawal queue.

## Glossary additions

- **Anniversary instant**: the deposit's own time of day, 12, 24, 36… calendar months later
  (Brussels, clamped per D27).
- **Loyalty bonus**: a points lot with reason `loyalty_bonus`, tied to one deposit lot and one
  anniversary.
- **Forfeited bonus**: what a withdrawal cost a lot's next anniversary. Derived, never stored.

## Acceptance criteria

All times Europe/Brussels. "The sweep runs for D" means `run_daily_sweep(D)` with the clock past
03:00 on D.

1. **Vests.** Given €120.00 deposited at 10:30 on 14 March 2026 (120 base points), when the sweep runs
   for 15 March 2027, then 12 bonus points are credited, dated 14 March 2027 10:30.
2. **Not before.** Given the same deposit, when the sweep runs for 14 March 2027, then no bonus is
   credited.
3. **Recurs, no compounding.** Given the same deposit untouched, when the sweep runs for 15 March
   2028, then another 12 points are credited (24 bonus points in total, not 25).
4. **Re-runnable.** Given year 1 was paid, when the sweep for 15 March 2027 runs again, or 14–16 March
   are caught up in order, then exactly 12 bonus points exist for year 1.
5. **Floors to nothing.** Given €7.00 deposited, when its anniversary passes, then no bonus movement
   exists.
6. **Vest before expire.** Given the year-1 bonus expires at 10:30 on 14 March 2028, when the sweep
   runs for 15 March 2028, then the year-2 bonus vests and the year-1 bonus expires; the balance
   includes the year-2 bonus.
7. **Partial withdrawal.** Given €100.00 deposited on 14 January 2026 and €100.00 on 14 June 2026,
   when €30.50 is withdrawn on 1 December 2026, then the January lot vests 6 points in January 2027,
   the June lot vests 10 points in June 2027, and history shows 4 points forfeited on 1 December 2026.
8. **Earlier bonuses stand.** Given a lot that vested its year-1 bonus, when all of it is withdrawn in
   year 2, then the year-1 points remain and no year-2 bonus vests.
9. **After the instant, before the sweep.** Given €120.00 deposited at 10:30 on 14 March 2026, when all
   of it is withdrawn at 20:00 on 14 March 2027, then the sweep for 15 March 2027 still credits 12
   points. Withdrawn at 09:00 that day instead, it credits nothing.
10. **Reversal after vesting.** Given that lot vested 12 points, when the deposit is reversed in April
    2027, then 132 points are clawed back and the balance may go negative.
11. **Visible.** Given a vested bonus and a forfeiture, when the customer opens History, then both
    appear with readable labels; the deposit lots page shows each lot's next bonus in points.

## Out of scope

Notifications about bonuses vesting or being forfeited (D38, D39), gifting, streak multipliers.
