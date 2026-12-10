"""Hybrid (semantic + lexical) catalog retrieval over the pgvector catalog.

Embeds the query with Azure OpenAI, fuses a vector-similarity arm and a
Postgres full-text arm with weighted Reciprocal Rank Fusion
(``db/sql/010_hybrid_search_candy.sql``), then reorders the fused candidates
with an LLM reranker. Commercial attributes (price/stock/aisle) come from the
``candy_inventory`` table, falling back to deterministic synthesis when a row is
missing so the cart/booking flow always has consistent values.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from app.config import Settings
from app.logging_config import log_trace_event
from app.schemas import CandyProduct
from app.schemas.catalog import CandyAvailability, CandySustainability
from app.services.catalog_base import BaseCatalogService
from app.services.db import Database, get_database, load_sql
from app.services.inventory import synthesize_inventory
from app.services.llm import build_chat_model, build_embedding_client
from app.services.rerank import RerankCandidate, llm_rerank
from app.services.observability import trace_observation


HYBRID_SQL_FILE = "010_hybrid_search_candy.sql"
WEEKDAY_SET = {
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
}


@dataclass(frozen=True)
class RetrievalMeta:
    method: str
    rrf_score: float | None = None
    semantic_rank: int | None = None
    lexical_rank: int | None = None
    rerank_score: float | None = None
    rerank_reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "rrf_score": round(self.rrf_score, 6) if self.rrf_score is not None else None,
            "semantic_rank": self.semantic_rank,
            "lexical_rank": self.lexical_rank,
            "rerank_score": self.rerank_score,
            "rerank_reason": self.rerank_reason,
        }


def _vector_literal(values: list[float]) -> str:
    return "[" + ",".join(repr(float(value)) for value in values) + "]"


def _ordinal_to_day(ordinal: str | None) -> list[int]:
    if ordinal is None:
        return []
    try:
        day = int(ordinal)
    except (TypeError, ValueError):
        return []
    return [day] if 1 <= day <= 31 else []


def map_availability(raw: dict[str, Any] | None) -> CandyAvailability:
    """Map the candy_embeddings availability JSONB to CandyAvailability."""

    if not raw:
        return CandyAvailability(cadence="daily")

    cadence = (raw.get("cadence") or "daily").casefold()
    batch_label = raw.get("batch_label")

    if cadence == "weekly":
        weekdays = [
            day.casefold()
            for day in (raw.get("made_on") or [])
            if isinstance(day, str) and day.casefold() in WEEKDAY_SET
        ]
        return CandyAvailability(
            cadence="weekly",
            weekdays=weekdays,
            description=batch_label,
        )

    if cadence == "monthly":
        monthly_rule = raw.get("monthly_rule") or {}
        monthly_days = _ordinal_to_day(monthly_rule.get("ordinal"))
        return CandyAvailability(
            cadence="monthly",
            monthly_days=monthly_days,
            description=batch_label,
            monthly_rule=monthly_rule,
        )

    if cadence == "retired":
        return CandyAvailability(
            cadence="retired",
            description=batch_label or "Not currently made for pickup",
        )

    return CandyAvailability(cadence="daily", description=batch_label)


class PgCandyCatalogService(BaseCatalogService):
    """Hybrid retrieval backed by Postgres + Azure OpenAI.

    The app drives the agent through ``run_sync`` (single request in flight), so
    the per-search retrieval metadata cached on the instance is read back
    immediately by ``product_to_summary`` before the next search overwrites it.
    """

    def __init__(self, settings: Settings, database: Database | None = None) -> None:
        self._settings = settings
        self._db = database or get_database()
        self._embed_client = None
        self._product_cache: dict[str, CandyProduct] = {}
        self._retrieval_meta: dict[str, RetrievalMeta] = {}

    # ----- public API (mirrors CandyCatalogService) -------------------------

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
        normalized_query = query.strip()

        with trace_observation(
            name="catalog-retrieve",
            as_type="retriever",
            input={
                "query": normalized_query,
                "limit": limit,
                "excluded_allergens": list(excluded_allergens),
                "excluded_product_ids": list(excluded_product_ids),
                "available_on": available_on.isoformat() if available_on else None,
                "available_weekday": normalized_weekday,
            }
        ) as retrieve_span:
            rows = self._run_hybrid_query(normalized_query)
            candidates: list[tuple[CandyProduct, RetrievalMeta]] = []
            for row in rows:
                product = self._row_to_candy_product(row)
                self._product_cache[product.product_id] = product

                if product.product_id in excluded_product_ids:
                    continue
                if self._has_excluded_allergen(product, excluded_allergens):
                    continue
                if available_on and not self.is_available_on(product, available_on):
                    continue
                if normalized_weekday and not self.is_available_on_weekday(
                    product, normalized_weekday
                ):
                    continue

                meta = RetrievalMeta(
                    method="hybrid",
                    rrf_score=row.get("rrf_score"),
                    semantic_rank=row.get("semantic_rank"),
                    lexical_rank=row.get("lexical_rank"),
                )
                candidates.append((product, meta))

            ordered = self._maybe_rerank(normalized_query, candidates)
            selected = ordered[:limit]

            self._retrieval_meta = {
                product.product_id: meta for product, meta in selected
            }
            self._log_search_results(
                trace_id=trace_id,
                query=normalized_query,
                excluded_allergens=excluded_allergens,
                excluded_product_ids=excluded_product_ids,
                available_on=available_on,
                available_weekday=normalized_weekday,
                limit=limit,
                candidate_count=len(candidates),
                selected=selected,
            )
            res = [product for product, _ in selected]
            if retrieve_span:
                retrieve_span.update(output=[p.product_id for p in res])
            return res

    def get_product(self, product_id: str) -> CandyProduct | None:
        cached = self._product_cache.get(product_id)
        if cached is not None:
            return cached

        sql = (
            "select e.code, e.product_name, e.brands, e.categories, "
            "e.allergens_tags, e.traces_tags, e.nutriscore_grade, e.availability, "
            "inv.price_cents, inv.stock_quantity, inv.pickup_available, inv.aisle "
            "from public.candy_embeddings e "
            "left join public.candy_inventory inv on inv.code = e.code "
            "where e.code = %s"
        )
        with self._db.connection() as conn, conn.cursor() as cursor:
            cursor.execute(sql, (product_id,))
            row = cursor.fetchone()
            if row is None:
                return None
            columns = [description.name for description in cursor.description]

        product = self._row_to_candy_product(dict(zip(columns, row)))
        self._product_cache[product.product_id] = product
        return product

    def retrieval_meta(self, product_id: str) -> dict[str, Any] | None:
        meta = self._retrieval_meta.get(product_id)
        return meta.as_dict() if meta else None

    # ----- internals --------------------------------------------------------

    def _run_hybrid_query(self, query: str) -> list[dict[str, Any]]:
        if not query:
            return self._fallback_rows()

        retrieval = self._settings.retrieval
        query_vector = self._embed_query(query)
        params = {
            "qvec": _vector_literal(query_vector),
            "qtext": query,
            "w_semantic": retrieval.semantic_weight,
            "w_lexical": retrieval.lexical_weight,
            "rrf_k": retrieval.rrf_k,
            "arm_limit": retrieval.arm_limit,
            "candidate_count": retrieval.candidate_count,
        }
        with self._db.connection() as conn, conn.cursor() as cursor:
            cursor.execute(load_sql(HYBRID_SQL_FILE), params)
            columns = [description.name for description in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

    def _fallback_rows(self) -> list[dict[str, Any]]:
        """Return in-stock items when there is no query text to rank by."""

        sql = (
            "select e.code, e.product_name, e.brands, e.categories, "
            "e.allergens_tags, e.traces_tags, e.nutriscore_grade, e.availability, "
            "inv.price_cents, inv.stock_quantity, inv.pickup_available, inv.aisle, "
            "null::float as rrf_score, null::bigint as semantic_rank, "
            "null::bigint as lexical_rank "
            "from public.candy_inventory inv "
            "join public.candy_embeddings e on e.code = inv.code "
            "where inv.stock_quantity > 0 "
            "order by inv.stock_quantity desc, inv.price_cents asc "
            "limit %s"
        )
        with self._db.connection() as conn, conn.cursor() as cursor:
            cursor.execute(sql, (self._settings.retrieval.candidate_count,))
            columns = [description.name for description in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

    def _embed_query(self, query: str) -> list[float]:
        if self._embed_client is None:
            self._embed_client = build_embedding_client(
                self._settings.azure_openai_embeddings
            )
        embeddings = self._settings.azure_openai_embeddings
        with trace_observation(
            name="openai-embedding",
            as_type="embedding",
            input=query,
            model=embeddings.deployment
        ) as embed_span:
            response = self._embed_client.embeddings.create(
                model=embeddings.deployment,
                input=[query],
                encoding_format="float",
                dimensions=embeddings.dimensions,
            )
            result = response.data[0].embedding
            if embed_span:
                embed_span.update(
                    usage_details={
                        "input_tokens": response.usage.prompt_tokens,
                        "total_tokens": response.usage.total_tokens
                    }
                )
            return result

    def _maybe_rerank(
        self,
        query: str,
        candidates: list[tuple[CandyProduct, RetrievalMeta]],
    ) -> list[tuple[CandyProduct, RetrievalMeta]]:
        if (
            not query
            or not candidates
            or not self._settings.retrieval.rerank_enabled
            or not self._settings.azure_openai.is_configured
        ):
            return candidates

        rerank_inputs = [
            RerankCandidate(
                code=product.product_id,
                name=product.display_name,
                brand=product.brand,
                category=product.category,
                snippet=", ".join(product.allergens),
            )
            for product, _ in candidates
        ]
        try:
            model = build_chat_model(self._settings.azure_openai)
            ranked = llm_rerank(query, rerank_inputs, model, top_k=len(candidates))
        except Exception as exc:  # noqa: BLE001 - rerank is best-effort
            log_trace_event("catalog.rerank_failed", error=str(exc))
            return candidates

        by_code = {product.product_id: (product, meta) for product, meta in candidates}
        reordered: list[tuple[CandyProduct, RetrievalMeta]] = []
        for item in ranked:
            entry = by_code.pop(item.code, None)
            if entry is None:
                continue
            product, meta = entry
            reordered.append(
                (
                    product,
                    RetrievalMeta(
                        method="hybrid+rerank",
                        rrf_score=meta.rrf_score,
                        semantic_rank=meta.semantic_rank,
                        lexical_rank=meta.lexical_rank,
                        rerank_score=item.score,
                        rerank_reason=item.reason or None,
                    ),
                )
            )

        # Any candidate the reranker dropped keeps its RRF order at the tail.
        reordered.extend(by_code.values())
        return reordered

    def _row_to_candy_product(self, row: dict[str, Any]) -> CandyProduct:
        code = row["code"]
        inventory = synthesize_inventory(code)
        price_cents = row.get("price_cents")
        stock_quantity = row.get("stock_quantity")
        pickup_available = row.get("pickup_available")
        aisle = row.get("aisle")

        return CandyProduct(
            product_id=code,
            display_name=row.get("product_name") or "(unnamed candy)",
            brand=row.get("brands"),
            category=row.get("categories"),
            aisle=aisle if aisle is not None else inventory.aisle,
            price_cents=price_cents if price_cents is not None else inventory.price_cents,
            stock_quantity=(
                stock_quantity
                if stock_quantity is not None
                else inventory.stock_quantity
            ),
            pickup_available=(
                pickup_available
                if pickup_available is not None
                else inventory.pickup_available
            ),
            allergens=list(row.get("allergens_tags") or []),
            traces=list(row.get("traces_tags") or []),
            sustainability=CandySustainability(
                nutriscore_grade=row.get("nutriscore_grade")
            ),
            availability=map_availability(row.get("availability")),
        )

    def _log_search_results(
        self,
        *,
        trace_id: str | None,
        query: str,
        excluded_allergens: set[str],
        excluded_product_ids: set[str],
        available_on: date | None,
        available_weekday: str | None,
        limit: int,
        candidate_count: int,
        selected: list[tuple[CandyProduct, RetrievalMeta]],
    ) -> None:
        log_trace_event(
            "catalog.search",
            trace_id=trace_id,
            backend="hybrid",
            query=query,
            excluded_allergens=sorted(excluded_allergens),
            excluded_product_ids=sorted(excluded_product_ids),
            available_on=available_on.isoformat() if available_on else None,
            available_weekday=available_weekday,
            limit=limit,
            candidate_count=candidate_count,
            results=[
                {
                    "product_id": product.product_id,
                    "name": product.display_name,
                    "brand": product.brand,
                    "category": product.category,
                    "price_cents": product.price_cents,
                    "stock_quantity": product.stock_quantity,
                    **meta.as_dict(),
                }
                for product, meta in selected
            ],
        )
