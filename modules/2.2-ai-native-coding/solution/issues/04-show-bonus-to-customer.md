# 04 · The customer sees their loyalty bonuses

[Bonus spec](../docs/specs/loyalty-rate-bonus.md) (decision 12; acceptance criterion 11)
Depends on: 01. Can run in parallel with 02.

## Behaviour

History labels `loyalty_bonus` and the forfeited movement readably. The deposit lots page shows, per
lot, the points it will vest at its next anniversary if left untouched.

## What this slice adds

- `next_bonus_points` on each deposit lot in `GET /api/customers/{id}/deposit-lots`, computed at the
  seam.
- Overview highlights the latest payout and lists upcoming anniversaries using the API projections.
  History can show just payouts and forfeitures.

## Acceptance tests

An API test for the new field. Check the page by hand, or extend `tests/ui-smoke.js`.

## Handover

Overview shows the projected next bonus. History labels payouts and forfeitures. The [API tests](../app/backend/tests/test_loyalty_bonus.py) check the figures and the [demo](../README.md#see-the-payout) shows them in the app.
