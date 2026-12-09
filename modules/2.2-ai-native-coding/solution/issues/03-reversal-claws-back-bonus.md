# 03 · A reversed deposit takes back the bonus it vested

[Bonus spec](../docs/specs/loyalty-rate-bonus.md) (decision 10; acceptance criterion 10)
Depends on: 01.

## Behaviour

A deposit reversal claws back the deposit's base points and every bonus its lot vested, once. The
balance may go negative (D11).

## What this slice adds

- `_on_deposit_reversed` includes vested bonuses in the clawback.
- A test that a redelivered reversal claws back nothing more.

## Acceptance tests

Criterion 10, plus redelivery, at the service seam.

## Handover

Clawback includes every posted bonus for the reversed deposit. The multi-year reversal and repeated delivery are covered in [the bonus tests](../app/backend/tests/test_loyalty_bonus.py).
