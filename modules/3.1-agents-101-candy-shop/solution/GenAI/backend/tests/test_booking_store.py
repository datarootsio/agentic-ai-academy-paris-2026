from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from app.schemas import OrderItem, OrderResponse
from app.services.bookings import BookingLimitReachedError, BookingStore


def make_order(order_id: str, pickup_date: date) -> OrderResponse:
    return OrderResponse(
        order_id=order_id,
        pickup_date=pickup_date,
        items=[
            OrderItem(
                product_id="7771717001231",
                name="Chocolate Blanco Sin Azucar",
                quantity=1,
            ),
        ],
        status="confirmed",
    )


class BookingStoreTests(TestCase):
    def test_add_booking_writes_order_to_json_file(self) -> None:
        with TemporaryDirectory() as temp_dir:
            file_path = Path(temp_dir) / "bookings.json"
            store = BookingStore(file_path=file_path)

            store.add_booking(make_order("CS-ONE", date(2026, 5, 25)))

            self.assertIn("CS-ONE", file_path.read_text(encoding="utf-8"))
            self.assertIn("2026-05-25", file_path.read_text(encoding="utf-8"))

    def test_add_booking_rejects_more_than_five_bookings_on_same_day(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = BookingStore(file_path=Path(temp_dir) / "bookings.json")
            pickup_date = date(2026, 5, 25)

            for index in range(5):
                store.add_booking(make_order(f"CS-{index}", pickup_date))

            with self.assertRaises(BookingLimitReachedError):
                store.add_booking(make_order("CS-SIX", pickup_date))

    def test_add_booking_allows_five_bookings_per_different_day(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = BookingStore(file_path=Path(temp_dir) / "bookings.json")

            for index in range(5):
                store.add_booking(make_order(f"CS-A-{index}", date(2026, 5, 25)))
                store.add_booking(make_order(f"CS-B-{index}", date(2026, 5, 26)))

            self.assertTrue((Path(temp_dir) / "bookings.json").exists())
