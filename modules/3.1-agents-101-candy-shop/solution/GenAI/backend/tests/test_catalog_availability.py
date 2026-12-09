from datetime import date
from unittest import TestCase

from app.services.catalog import get_candy_catalog_service


class CatalogAvailabilityTests(TestCase):
    def test_weekly_product_is_only_available_on_its_batch_day(self) -> None:
        service = get_candy_catalog_service()
        product = service.get_product("5425007881899")

        self.assertIsNotNone(product)
        assert product is not None

        available = service.pickup_availability(product, date(2026, 6, 3))
        unavailable = service.pickup_availability(product, date(2026, 6, 4))

        self.assertTrue(available.available)
        self.assertFalse(unavailable.available)
        self.assertEqual(unavailable.next_pickup_date, date(2026, 6, 10))

    def test_monthly_product_uses_nth_weekday_drop(self) -> None:
        service = get_candy_catalog_service()
        product = service.get_product("7771717001231")

        self.assertIsNotNone(product)
        assert product is not None

        too_early = service.pickup_availability(product, date(2026, 6, 10))
        drop_day = service.pickup_availability(product, date(2026, 6, 17))

        self.assertFalse(too_early.available)
        self.assertEqual(too_early.next_pickup_date, date(2026, 6, 17))
        self.assertTrue(drop_day.available)

    def test_paused_product_has_no_next_pickup_date(self) -> None:
        service = get_candy_catalog_service()
        product = service.get_product("7798136347559")

        self.assertIsNotNone(product)
        assert product is not None

        availability = service.pickup_availability(product, date(2026, 6, 3))

        self.assertFalse(availability.available)
        self.assertIsNone(availability.next_pickup_date)
