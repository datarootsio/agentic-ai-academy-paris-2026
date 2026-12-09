"""Pickup availability follows the `availability` schema of the shipped catalog."""

from datetime import date
from unittest import TestCase

from app.schemas import CandyCatalog, CandyProduct
from app.services.catalog import CandyCatalogService

# 2026-12-04 is a Friday.
FRIDAY = date(2026, 12, 4)


def make_product(availability: dict) -> CandyProduct:
    return CandyProduct.model_validate(
        {
            "product_id": "p1",
            "display_name": "Test Candy",
            "pickup_available": True,
            "stock_quantity": 10,
            "availability": availability,
        }
    )


def make_service(product: CandyProduct) -> CandyCatalogService:
    return CandyCatalogService(CandyCatalog(products=[product]))


WEEKLY_SATURDAY = {
    "cadence": "weekly",
    "made_on": ["saturday"],
    "batch_label": "saturday rope-pull batch",
    "pickup_window_days": 1,
}
MONTHLY_SECOND_TUESDAY = {
    "cadence": "monthly",
    "made_on": ["tuesday"],
    "monthly_rule": {"ordinal": "second", "weekday": "tuesday"},
    "batch_label": "second tuesday ganache drop",
    "pickup_window_days": 1,
}
PAUSED = {
    "cadence": "paused",
    "made_on": ["wednesday"],
    "batch_label": "paused; last known wednesday tempering run",
    "pickup_window_days": 1,
}


class WeeklyAvailabilityTests(TestCase):
    def setUp(self) -> None:
        self.product = make_product(WEEKLY_SATURDAY)
        self.service = make_service(self.product)

    def test_available_on_made_on_weekday(self) -> None:
        self.assertTrue(self.service.is_available_on(self.product, date(2026, 12, 5)))

    def test_not_available_on_other_weekdays(self) -> None:
        self.assertFalse(self.service.is_available_on(self.product, FRIDAY))

    def test_pickup_window_extends_after_made_on_day(self) -> None:
        product = make_product({**WEEKLY_SATURDAY, "pickup_window_days": 2})
        service = make_service(product)
        self.assertTrue(service.is_available_on(product, date(2026, 12, 6)))

    def test_next_available_date_is_next_saturday(self) -> None:
        self.assertEqual(
            self.service.next_available_date(self.product, FRIDAY),
            date(2026, 12, 5),
        )

    def test_summary_names_the_weekday(self) -> None:
        self.assertEqual(
            self.service.availability_summary(self.product, FRIDAY),
            "Made on Saturday",
        )

    def test_weekday_question_matches_made_on(self) -> None:
        self.assertTrue(self.service.is_available_on_weekday(self.product, "sat"))
        self.assertFalse(self.service.is_available_on_weekday(self.product, "friday"))


class MonthlyAvailabilityTests(TestCase):
    def setUp(self) -> None:
        self.product = make_product(MONTHLY_SECOND_TUESDAY)
        self.service = make_service(self.product)

    def test_available_on_second_tuesday_only(self) -> None:
        self.assertTrue(self.service.is_available_on(self.product, date(2026, 12, 8)))
        self.assertFalse(self.service.is_available_on(self.product, date(2026, 12, 1)))
        self.assertFalse(self.service.is_available_on(self.product, date(2026, 12, 15)))

    def test_next_available_date_rolls_into_next_month(self) -> None:
        self.assertEqual(
            self.service.next_available_date(self.product, date(2026, 12, 9)),
            date(2027, 1, 12),
        )

    def test_summary_describes_the_rule(self) -> None:
        self.assertEqual(
            self.service.availability_summary(self.product, FRIDAY),
            "Rare batch on the second Tuesday of each month",
        )


class PausedAvailabilityTests(TestCase):
    def setUp(self) -> None:
        self.product = make_product(PAUSED)
        self.service = make_service(self.product)

    def test_never_available(self) -> None:
        self.assertFalse(self.service.is_available_on(self.product, date(2026, 12, 9)))
        self.assertIsNone(self.service.next_available_date(self.product, FRIDAY))

    def test_summary_says_paused(self) -> None:
        self.assertEqual(
            self.service.availability_summary(self.product, FRIDAY),
            "Production paused, not available for pickup",
        )
