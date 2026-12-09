"""Loyalty decisions exercised through events, customer reads and the overnight sweep."""

from datetime import datetime
from decimal import Decimal

import pytest

from saving_streak.events import DepositReversed, MoneyDeposited, MoneyWithdrawn
from saving_streak.events import MovementReason as Reason


def save(service, amount="120", deposit_id="march"):
    service.handle(MoneyDeposited("alice", "savings", deposit_id, Decimal(amount)))


def withdraw(service, amount, reference="withdrawal"):
    service.handle(MoneyWithdrawn("alice", "savings", reference, Decimal(amount)))


def movements(service, reason):
    return [movement for movement in service.history("alice") if movement.reason == reason]


@pytest.mark.parametrize(("hour", "minute", "earned"), [(9, 0, 0), (10, 30, 12), (20, 0, 12)])
def test_withdrawal_either_side_of_anniversary(client, clock, service, hour, minute, earned):
    save(service)  # 14 March 2026 at 10:30 in Brussels
    clock.set(datetime(2027, 3, 14, hour, minute))
    assert service.run_daily_sweep().bonus_points_awarded == 0
    withdraw(service, "120")

    clock.set(datetime(2027, 3, 15, 3))
    sweep = "/api/sweeps/daily"
    assert client.post(sweep, json={}).json()["bonus_points_awarded"] == earned
    assert client.post(sweep, json={}).json()["bonus_points_awarded"] == 0
    history = client.get("/api/customers/alice/points/history").json()["movements"]
    bonuses = [row for row in history if row["reason"] == "loyalty_bonus"]
    expected = [(12, "2027-03-14T10:30:00+01:00")] if earned else []
    assert [(row["points"], row["occurred_at"]) for row in bonuses] == expected


def test_partial_fifo_withdrawal_projects_and_vests_on_each_lots_own_clock(service, clock, client):
    clock.set(datetime(2026, 1, 14, 10))
    save(service, "100", "january")
    clock.set(datetime(2026, 6, 14, 10))
    save(service, "100", "june")
    clock.set(datetime(2026, 12, 1, 12))
    withdraw(service, "30.50")
    withdraw(service, "30.50")  # redelivery
    lots = client.get("/api/customers/alice/deposit-lots").json()["lots"]
    assert [(lot["outstanding_eur"], lot["next_bonus_points"]) for lot in lots] == [
        ("69.50", 6),
        ("100.00", 10),
    ]
    (loss,) = movements(service, Reason.BONUS_FORFEITED)
    assert loss.points == 0 and "by 4 points" in loss.description
    clock.set(datetime(2027, 6, 15, 3))
    assert service.run_daily_sweep().bonus_points_awarded == 16
    assert [(m.occurred_at.month, m.points) for m in movements(service, Reason.LOYALTY_BONUS)] == [
        (6, 10),
        (1, 6),
    ]


def test_leap_day_catchup_recurrence_expiry_and_clawback(service, clock):
    clock.set(datetime(2024, 2, 29, 10, 30))
    save(service)
    save(service, "7", "too-small")
    clock.set(datetime(2028, 3, 1, 3))
    result = service.run_daily_sweep()
    assert result.bonus_points_awarded == 48
    assert service.balance("alice") == 12
    assert [(m.occurred_at.day, m.points) for m in movements(service, Reason.LOYALTY_BONUS)] == [
        (29, 12),
        (28, 12),
        (28, 12),
        (28, 12),
    ]
    assert sum(m.points == -12 for m in movements(service, Reason.EXPIRY)) == 3
    assert service.run_daily_sweep().bonus_points_awarded == 0

    reversal = DepositReversed("alice", "march")
    assert service.handle(reversal).points_delta == -168
    assert service.handle(reversal).points_delta == 0
    assert service.balance("alice") == -156
    assert service.run_daily_sweep().bonus_points_awarded == 0


def test_reversal_reallocates_the_forfeiture_to_the_surviving_lot(service, clock):
    save(service, "100")
    clock.set(datetime(2026, 4, 1))
    save(service, "29", "april")
    withdraw(service, "30.50")
    assert "by 4 points" in movements(service, Reason.BONUS_FORFEITED)[0].description
    service.handle(DepositReversed("alice", "march"))
    (loss,) = movements(service, Reason.BONUS_FORFEITED)
    assert (
        loss.points == 0 and "01 Apr 2026" in loss.description and "by 2 points" in loss.description
    )
    clock.set(datetime(2027, 4, 2, 3))
    assert service.run_daily_sweep().bonus_points_awarded == 0


def test_existing_starter_lots_keep_their_terms_after_upgrade(ledger_conn, service, clock):
    from saving_streak.migrations import ensure_schema

    save(service, "100", "before-launch")
    # Recreate the starter schema in this fixture, keeping its real deposit and points rows.
    ledger_conn.execute("ALTER TABLE deposit_ledger DROP COLUMN earns_bonus")
    ensure_schema(ledger_conn)
    save(service, "120", "after-launch")
    withdraw(service, "100")  # consumes the older, ineligible deposit
    assert movements(service, Reason.BONUS_FORFEITED) == []
    clock.set(datetime(2027, 3, 15, 3))
    assert service.run_daily_sweep().bonus_points_awarded == 12
    ensure_schema(ledger_conn)
    assert service.run_daily_sweep().bonus_points_awarded == 0


def test_overlapping_sweeps_and_restart_leave_one_payout(service, clock, db_file):
    from concurrent.futures import ThreadPoolExecutor

    from saving_streak.banking import DemoBanking
    from saving_streak.db import connection

    save(service)
    clock.set(datetime(2027, 3, 15, 3))

    def sweep(_):
        with connection(db_file) as conn:
            return DemoBanking(conn, clock).service.run_daily_sweep().bonus_points_awarded

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(sweep, range(2))) == [0, 12]
    assert sweep(None) == 0
    assert [m.points for m in movements(service, Reason.LOYALTY_BONUS)] == [12]
