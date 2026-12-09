# 02 · A withdrawal forfeits that year's bonus on what it takes

[Bonus spec](../docs/specs/loyalty-rate-bonus.md) (decisions 4, 8, 9; acceptance criteria 7–9)
Depends on: 01. Can run in parallel with 04.

## Behaviour

A lot vests on what was still standing at its anniversary instant. A withdrawal before that instant
reduces next year's bonus on that lot; the part left standing keeps its anniversary. Bonuses already
vested stay. History shows what a withdrawal forfeited, as a 0-point movement derived on read.

## What this slice adds

- Vesting reads the lot's outstanding amount **at the anniversary instant**, not at sweep time.
- A derived "bonus forfeited" movement in `history`, computed like pending expiries. Nothing new is
  stored.
- An update to D28 in `saving-streak-spec.md` recording decision 9.

## Acceptance tests

Criteria 7–9 at the service seam.

## Handover

FIFO replay preserves the amount standing at each anniversary. The partial-withdrawal and morning/evening cases are covered in [the bonus tests](../app/backend/tests/test_loyalty_bonus.py).
