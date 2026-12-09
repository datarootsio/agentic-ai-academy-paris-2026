from __future__ import annotations

import json
from pathlib import Path
from threading import Lock

from app.schemas import OrderResponse


MAX_BOOKINGS_PER_DAY = 5
BOOKINGS_FILE = Path(__file__).resolve().parents[3] / "data" / "bookings.json"


class BookingLimitReachedError(RuntimeError):
    def __init__(self, pickup_date: str) -> None:
        super().__init__(f"No pickup booking slots are available for {pickup_date}.")
        self.pickup_date = pickup_date


class BookingStore:
    def __init__(
        self,
        file_path: Path = BOOKINGS_FILE,
        max_bookings_per_day: int = MAX_BOOKINGS_PER_DAY,
    ) -> None:
        self.file_path = file_path
        self.max_bookings_per_day = max_bookings_per_day
        self._lock = Lock()

    def add_booking(self, order: OrderResponse) -> None:
        pickup_date = order.pickup_date.isoformat()

        with self._lock:
            data = self._read_data()
            bookings = data.setdefault("bookings", [])
            booking_count = sum(
                1
                for booking in bookings
                if booking.get("pickup_date") == pickup_date
                and booking.get("status", "confirmed") == "confirmed"
            )

            if booking_count >= self.max_bookings_per_day:
                raise BookingLimitReachedError(pickup_date)

            bookings.append(order.model_dump(mode="json"))
            self._write_data(data)

    def _read_data(self) -> dict[str, list[dict[str, object]]]:
        if not self.file_path.exists():
            return {"bookings": []}

        with self.file_path.open(encoding="utf-8") as bookings_file:
            data = json.load(bookings_file)

        if not isinstance(data, dict) or not isinstance(data.get("bookings"), list):
            raise ValueError(f"Booking data file has an invalid format: {self.file_path}")

        return data

    def _write_data(self, data: dict[str, list[dict[str, object]]]) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("w", encoding="utf-8") as bookings_file:
            json.dump(data, bookings_file, indent=2)
            bookings_file.write("\n")


booking_store = BookingStore()


def get_booking_store() -> BookingStore:
    return booking_store
