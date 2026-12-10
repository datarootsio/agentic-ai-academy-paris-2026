"""Deterministic price/stock synthesis for catalog items.

The candy_embeddings catalog (~226k rows) has no commercial attributes, so we
derive price, stock, pickup availability, and aisle from a stable hash of the
product ``code``. This is the single source of truth: the generation script
(``scripts/generate_candy_inventory.py``) persists these values into
``public.candy_inventory``, and the backend recomputes the identical values as a
fallback when an inventory row is missing. Because the mapping is pure and
deterministic, the cart total a user sees always matches what is stored.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass


AISLES = ("Counter Display", "Pickup Counter", "Pre-Order Only")

PRICE_FLOOR_CENTS = 99
PRICE_SPAN_CENTS = 1901  # 0.99 .. 19.99
OUT_OF_STOCK_PERCENT = 10  # ~10% of items are out of stock
MAX_STOCK = 60
PICKUP_UNAVAILABLE_PERCENT = 5  # ~5% not available for pickup


@dataclass(frozen=True)
class Inventory:
    code: str
    price_cents: int
    stock_quantity: int
    pickup_available: bool
    aisle: str


def _stable_int(code: str, salt: str) -> int:
    digest = hashlib.blake2b(f"{salt}:{code}".encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big")


def synthesize_inventory(code: str) -> Inventory:
    """Return deterministic commercial attributes for a product code."""

    price_cents = PRICE_FLOOR_CENTS + (_stable_int(code, "price") % PRICE_SPAN_CENTS)

    if _stable_int(code, "oos") % 100 < OUT_OF_STOCK_PERCENT:
        stock_quantity = 0
    else:
        stock_quantity = 1 + (_stable_int(code, "qty") % MAX_STOCK)

    pickup_available = _stable_int(code, "pickup") % 100 >= PICKUP_UNAVAILABLE_PERCENT
    aisle = AISLES[_stable_int(code, "aisle") % len(AISLES)]

    return Inventory(
        code=code,
        price_cents=price_cents,
        stock_quantity=stock_quantity,
        pickup_available=pickup_available,
        aisle=aisle,
    )
