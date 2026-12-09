# Saving Streak with the loyalty bonus

This is the workshop starter with the annual loyalty bonus implemented. The same FastAPI, SQLite and React app handles deposits, withdrawals, reversals, rewards and customer history.

## Run locally

You need Python 3.10+, uv and Node 20. Start each command block in a separate terminal opened at this folder.

```sh
cd app/backend
uv sync --frozen
uv run uvicorn saving_streak.api:app --host 127.0.0.1 --port 8789
```

```sh
cd app/frontend
npm ci
npm run dev
```

Open [the completed app](http://127.0.0.1:5275). It uses its own SQLite file in `app/backend/`. The starter can run alongside it.

## See the payout

1. Choose **Continue as Anke Peeters**. On **Overview**, compare **Latest loyalty bonus** with **Upcoming bonuses**. The timeline shows the expected points at each deposit anniversary if the remaining money stays in savings.
2. Select **View bonus history** to see payouts and forfeitures. On a fresh database Anke has one **Loyalty bonus** of **+12**. Her €120 deposit reached its anniversary at 10:30 Brussels time. She withdrew it at 20:00. The following morning’s sweep credited the points, dated at the anniversary. A separate **Bonus forfeited** entry records the effect on her next anniversary and moves zero points.
3. Run the sweep again, refresh History and check that the +12 appears once.

```sh
curl -sS -X POST http://127.0.0.1:8789/api/sweeps/daily -H 'Content-Type: application/json' -d '{}'
```

The example uses the real event and sweep handlers during the first sign-in. To demonstrate both sides of the time boundary on a newly created deposit, run the focused test from `app/backend`:

```sh
uv run pytest -v tests/test_loyalty_bonus.py -k withdrawal_either_side_of_anniversary
```

The service exposes the daily sweep so a scheduler or trainer can invoke it. The local server does not install a scheduler.

## Decisions and checks

The [bonus spec](docs/specs/loyalty-rate-bonus.md) records the product decisions. The [tickets](issues/) link them to the implementation and tests. The bonus pays one whole point per €10 still in a deposit at each anniversary. An ordinary withdrawal leaves earned bonuses intact. Reversing the original deposit claws back its base points and all bonuses paid from it.

The reference uses a forward-only rollout. Deposits already in an upgraded starter database keep their original terms. A fresh solution database creates Anke’s example deposit under the new terms.

```sh
# From app/backend
uv run pytest
uv run ruff check .

# From app/frontend
npm run lint
npm run build
```
