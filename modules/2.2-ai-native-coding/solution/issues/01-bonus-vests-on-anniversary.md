# 01 · An untouched deposit lot vests a loyalty bonus on its anniversary

[Bonus spec](../docs/specs/loyalty-rate-bonus.md) (decisions 1–3, 5–7, 11; acceptance criteria 1–6)
Depends on: nothing.

## Behaviour

When the daily sweep runs for a night after a deposit lot's anniversary instant, it credits 10% of
the lot's base points, floored, as a new points lot dated at the anniversary. Once per lot per
anniversary, however often the night is re-run or caught up.

## What this slice adds

- A `loyalty_bonus` movement reason.
- Vesting in `run_daily_sweep`, before expiry.
- The bonus is a normal points lot, so it expires 12 months later like any other (D19).

## Acceptance tests

Criteria 1–6, at the service seam, table-driven where the cases share a shape (T4). Time passes
through `FixedClock` and `run_daily_sweep` only.

## Not in this slice

Withdrawals and reversals changing the bonus, anything in the frontend.

## Handover

The sweep records each eligible anniversary once. The recurring and catch-up cases are covered in [the bonus tests](../app/backend/tests/test_loyalty_bonus.py).
