import json
import math
from collections import Counter
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

from app.config import get_settings
from app.logging_config import log_trace_event
from app.schemas import CandyCatalog, CandyProduct
from app.services.catalog_base import BaseCatalogService


CATALOG_PATH = Path(__file__).resolve().parents[3] / "data" / "curated_catalog.json"
BM25_K1 = 1.5
BM25_B = 0.75


@dataclass(frozen=True)
class CatalogSearchEntry:
    product: CandyProduct
    token_counts: Counter[str]
    length: int


class CandyCatalogService(BaseCatalogService):
    """In-memory BM25 search over the curated catalog (offline fallback)."""

    def __init__(self, catalog: CandyCatalog):
        self._catalog = catalog
        self._entries = tuple(self._build_entry(product) for product in catalog.products)
        self._document_count = len(self._entries)
        self._average_document_length = (
            sum(entry.length for entry in self._entries) / self._document_count
            if self._document_count
            else 0
        )
        self._document_frequencies = self._build_document_frequencies()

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
        excluded_allergens = excluded_allergens or set()
        excluded_product_ids = excluded_product_ids or set()
        normalized_weekday = self.normalize_weekday(available_weekday)
        query_tokens = self._tokenize(query) - excluded_allergens
        scored_entries: list[tuple[float, CandyProduct]] = []

        for entry in self._entries:
            if entry.product.product_id in excluded_product_ids:
                continue

            if self._has_excluded_allergen(entry.product, excluded_allergens):
                continue

            if available_on and not self.is_available_on(entry.product, available_on):
                continue

            if normalized_weekday and not self.is_available_on_weekday(
                entry.product,
                normalized_weekday,
            ):
                continue

            score = self._score_entry(entry, query_tokens)

            if score > 0:
                scored_entries.append((score, entry.product))

        if not scored_entries and not query_tokens:
            products = self._fallback_products(
                limit,
                excluded_allergens=excluded_allergens,
                excluded_product_ids=excluded_product_ids,
                available_on=available_on,
                available_weekday=normalized_weekday,
            )
            self._log_search_results(
                trace_id=trace_id,
                query=query,
                query_tokens=query_tokens,
                excluded_allergens=excluded_allergens,
                excluded_product_ids=excluded_product_ids,
                available_on=available_on,
                available_weekday=normalized_weekday,
                limit=limit,
                fallback=True,
                scored_entries=[(0, product) for product in products],
            )
            return products

        if not scored_entries:
            self._log_search_results(
                trace_id=trace_id,
                query=query,
                query_tokens=query_tokens,
                excluded_allergens=excluded_allergens,
                excluded_product_ids=excluded_product_ids,
                available_on=available_on,
                available_weekday=normalized_weekday,
                limit=limit,
                fallback=False,
                scored_entries=[],
            )
            return []

        scored_entries.sort(
            key=lambda item: (
                -item[0],
                -(item[1].stock_quantity or 0),
                item[1].price_cents or 10**9,
                item[1].display_name,
            )
        )
        selected_entries = scored_entries[:limit]
        self._log_search_results(
            trace_id=trace_id,
            query=query,
            query_tokens=query_tokens,
            excluded_allergens=excluded_allergens,
            excluded_product_ids=excluded_product_ids,
            available_on=available_on,
            available_weekday=normalized_weekday,
            limit=limit,
            fallback=False,
            scored_entries=selected_entries,
        )
        return [product for _, product in selected_entries]

    def get_product(self, product_id: str) -> CandyProduct | None:
        for entry in self._entries:
            if entry.product.product_id == product_id:
                return entry.product

        return None

    def _build_entry(self, product: CandyProduct) -> CatalogSearchEntry:
        tokens = self._product_tokens(product)

        return CatalogSearchEntry(
            product=product,
            token_counts=Counter(tokens),
            length=len(tokens),
        )

    def _fallback_products(
        self,
        limit: int,
        excluded_allergens: set[str] | None = None,
        excluded_product_ids: set[str] | None = None,
        available_on: date | None = None,
        available_weekday: str | None = None,
    ) -> list[CandyProduct]:
        excluded_allergens = excluded_allergens or set()
        excluded_product_ids = excluded_product_ids or set()
        normalized_weekday = self.normalize_weekday(available_weekday)
        products = [
            entry.product
            for entry in self._entries
            if (entry.product.stock_quantity or 0) > 0
            and entry.product.product_id not in excluded_product_ids
            and not self._has_excluded_allergen(entry.product, excluded_allergens)
            and (
                available_on is None
                or self.is_available_on(entry.product, available_on)
            )
            and (
                normalized_weekday is None
                or self.is_available_on_weekday(entry.product, normalized_weekday)
            )
        ]
        products.sort(
            key=lambda product: (
                -(product.stock_quantity or 0),
                product.price_cents or 10**9,
                product.display_name,
            )
        )
        return products[:limit]

    def _log_search_results(
        self,
        *,
        trace_id: str | None,
        query: str,
        query_tokens: set[str],
        excluded_allergens: set[str],
        excluded_product_ids: set[str],
        available_on: date | None,
        available_weekday: str | None,
        limit: int,
        fallback: bool,
        scored_entries: list[tuple[float, CandyProduct]],
    ) -> None:
        log_trace_event(
            "catalog.search",
            trace_id=trace_id,
            query=query,
            query_tokens=sorted(query_tokens),
            excluded_allergens=sorted(excluded_allergens),
            excluded_product_ids=sorted(excluded_product_ids),
            available_on=available_on.isoformat() if available_on else None,
            available_weekday=available_weekday,
            limit=limit,
            fallback=fallback,
            results=[
                {
                    "score": round(score, 4),
                    "product_id": product.product_id,
                    "name": product.display_name,
                    "brand": product.brand,
                    "category": product.category,
                    "price_cents": product.price_cents,
                    "stock_quantity": product.stock_quantity,
                    "aisle": product.aisle,
                    "pickup_available": product.pickup_available,
                    "availability": product.availability.model_dump(mode="json"),
                }
                for score, product in scored_entries
            ],
        )

    def _score_entry(
        self,
        entry: CatalogSearchEntry,
        query_tokens: set[str],
    ) -> float:
        if not query_tokens or not self._document_count or not self._average_document_length:
            return 0

        score = 0.0

        for token in query_tokens:
            frequency = entry.token_counts.get(token, 0)

            if frequency == 0:
                continue

            document_frequency = self._document_frequencies[token]
            idf = math.log(
                1
                + (
                    (self._document_count - document_frequency + 0.5)
                    / (document_frequency + 0.5)
                )
            )
            denominator = frequency + BM25_K1 * (
                1 - BM25_B + BM25_B * (entry.length / self._average_document_length)
            )
            score += idf * ((frequency * (BM25_K1 + 1)) / denominator)

        if score > 0 and (entry.product.stock_quantity or 0) > 0:
            score += 0.01

        return score

    def _build_document_frequencies(self) -> Counter[str]:
        document_frequencies: Counter[str] = Counter()

        for entry in self._entries:
            document_frequencies.update(entry.token_counts.keys())

        return document_frequencies

    def _product_tokens(self, product: CandyProduct) -> list[str]:
        tokens: list[str] = []
        weighted_fields = [
            (product.display_name, 3),
            (product.brand or "", 2),
            (product.category or "", 2),
            (" ".join(product.labels), 1),
            (" ".join(product.allergens + product.traces), 1),
        ]

        for text, weight in weighted_fields:
            field_tokens = self._tokenize(text)

            for _ in range(weight):
                tokens.extend(field_tokens)

        return tokens


@lru_cache
def get_candy_catalog() -> CandyCatalog:
    return CandyCatalog.model_validate(json.loads(CATALOG_PATH.read_text()))


@lru_cache
def get_candy_catalog_service() -> CandyCatalogService:
    return CandyCatalogService(get_candy_catalog())


@lru_cache
def get_catalog_service() -> BaseCatalogService:
    """Return the hybrid Postgres service."""

    settings = get_settings()
    from app.services.catalog_pg import PgCandyCatalogService
    return PgCandyCatalogService(settings)
