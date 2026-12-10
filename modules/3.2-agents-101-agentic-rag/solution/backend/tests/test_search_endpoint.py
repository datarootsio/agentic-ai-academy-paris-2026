"""Tests for the ``POST /api/search`` retrieval endpoint.

The endpoint reuses the same hybrid search seam the chat agent calls, but the
catalog service is replaced here with an in-memory fake (via FastAPI dependency
override) so the test is deterministic and needs neither Postgres nor Azure.
"""

from datetime import date

from fastapi.testclient import TestClient

from app.main import app
from app.schemas import CandyProduct
from app.schemas.catalog import CandyAvailability
from app.services.catalog import get_catalog_service
from app.services.catalog_base import BaseCatalogService


class FakeCatalogService(BaseCatalogService):
    """Returns a fixed product list, inheriting the real availability helpers."""

    def __init__(self, products: list[CandyProduct]) -> None:
        self._products = products
        self.last_call: dict[str, object] = {}

    def find_relevant_products(
        self,
        query: str,
        limit: int = 5,
        trace_id: str | None = None,
        excluded_allergens: set[str] | None = None,
        excluded_product_ids: set[str] | None = None,
        available_on: date | None = None,
        available_weekday: str | None = None,
    ) -> list[CandyProduct]:
        self.last_call = {"query": query, "limit": limit}
        return self._products[:limit]

    def get_product(self, product_id: str) -> CandyProduct | None:
        return next(
            (p for p in self._products if p.product_id == product_id),
            None,
        )


def _product(product_id: str, name: str) -> CandyProduct:
    return CandyProduct(
        product_id=product_id,
        display_name=name,
        brand="Cocoa Co",
        category="dark chocolate",
        price_cents=349,
        stock_quantity=12,
        pickup_available=True,
        allergens=["en:milk", "en:soybeans"],
        availability=CandyAvailability(cadence="daily"),
    )


def _client(products: list[CandyProduct]) -> TestClient:
    fake = FakeCatalogService(products)
    app.dependency_overrides[get_catalog_service] = lambda: fake
    client = TestClient(app)
    client.fake = fake  # type: ignore[attr-defined]
    return client


def test_search_returns_trimmed_hits() -> None:
    products = [_product("p1", "Velvet Dark Bar"), _product("p2", "Bitter Bloom")]
    client = _client(products)
    try:
        response = client.post(
            "/api/search", json={"query": "dark chocolate", "limit": 5}
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    hits = response.json()
    assert len(hits) == 2

    first = hits[0]
    assert first["product_id"] == "p1"
    assert first["name"] == "Velvet Dark Bar"
    assert first["brand"] == "Cocoa Co"
    assert first["category"] == "dark chocolate"
    assert first["price"] == "$3.49"
    assert first["price_cents"] == 349
    assert first["pickup_available"] is True
    # Allergen tags are flattened to a friendly, de-prefixed form.
    assert first["allergens"] == ["Milk", "Soybeans"]
    # Availability is summarised to a human sentence, not the raw cadence object.
    assert first["availability_summary"] == "Made fresh every day"

    # The payload is *trimmed*: heavy / internal fields never reach the client.
    assert "nutrition" not in first
    assert "ingredients" not in first
    assert "retrieval_method" not in first
    assert "rrf_score" not in first


def test_search_clamps_limit_and_forwards_query() -> None:
    products = [_product(f"p{i}", f"Bar {i}") for i in range(50)]
    client = _client(products)
    try:
        # Over the cap (max 40); the service should still be asked for a bounded limit.
        response = client.post("/api/search", json={"query": "caramel", "limit": 999})
        fake = client.fake  # type: ignore[attr-defined]
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert fake.last_call["query"] == "caramel"
    assert fake.last_call["limit"] == 40
    assert len(response.json()) == 40


def test_search_rejects_empty_query() -> None:
    client = _client([])
    try:
        response = client.post("/api/search", json={"query": "", "limit": 5})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
