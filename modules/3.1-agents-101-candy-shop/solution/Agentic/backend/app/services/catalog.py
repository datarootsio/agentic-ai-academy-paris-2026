import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from app.logging_config import log_trace_event
from app.schemas import CandyAvailability, CandyCatalog, CandyProduct


CATALOG_PATH = Path(__file__).resolve().parents[3] / "data" / "curated_catalog.json"
TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
STOP_WORDS = {
    "i",
    "me",
    "my",
    "myself",
    "we",
    "our",
    "ours",
    "ourselves",
    "you",
    "your",
    "yours",
    "yourself",
    "yourselves",
    "he",
    "him",
    "his",
    "himself",
    "she",
    "her",
    "hers",
    "herself",
    "it",
    "its",
    "itself",
    "they",
    "them",
    "their",
    "theirs",
    "themselves",
    "what",
    "which",
    "who",
    "whom",
    "this",
    "that",
    "these",
    "those",
    "am",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "have",
    "has",
    "had",
    "having",
    "do",
    "does",
    "did",
    "doing",
    "a",
    "an",
    "the",
    "and",
    "but",
    "if",
    "or",
    "because",
    "as",
    "until",
    "while",
    "of",
    "at",
    "by",
    "for",
    "with",
    "about",
    "against",
    "between",
    "into",
    "through",
    "during",
    "before",
    "after",
    "above",
    "below",
    "to",
    "from",
    "up",
    "down",
    "in",
    "out",
    "on",
    "off",
    "over",
    "under",
    "again",
    "further",
    "then",
    "once",
    "here",
    "hmm",
    "there",
    "when",
    "where",
    "why",
    "how",
    "all",
    "any",
    "both",
    "each",
    "few",
    "more",
    "most",
    "other",
    "some",
    "such",
    "no",
    "nor",
    "not",
    "only",
    "own",
    "same",
    "so",
    "than",
    "too",
    "very",
    "s",
    "t",
    "can",
    "will",
    "just",
    "don",
    "should",
    "now",
    "available",
    "allergic",
    "allergy",
    "also",
    "contain",
    "free",
    "like",
    "love",
    "need",
    "order",
    "option",
    "please",
    "show",
    "want",
    "would",
    "candy",
    "yes",
    "collect",
    "daily",
    "friday",
    "fresh",
    "made",
    "monday",
    "monthly",
    "pickup",
    "ready",
    "saturday",
    "sunday",
    "thursday",
    "today",
    "tomorrow",
    "tuesday",
    "wednesday",
    "weekly",
}
TOKEN_ALIASES = {
    "chocolat": "chocolate",
    "chocolatey": "chocolate",
    "chocolaty": "chocolate",
    "chocolatye": "chocolate",
    "nute": "nut",
}
ALLERGEN_ALIASES = {
    "almond": {"almond", "nut"},
    "egg": {"egg"},
    "gelatin": {"gelatin"},
    "gluten": {"gluten"},
    "milk": {"milk"},
    "nut": {"nut", "peanut"},
    "nute": {"nut", "peanut"},
    "peanut": {"peanut", "nut"},
    "sesame": {"sesame"},
    "soy": {"soybean"},
    "soybean": {"soybean"},
}
ALLERGEN_CONSTRAINT_WORDS = {
    "allergic",
    "allergy",
    "avoid",
    "free",
    "without",
}
NEGATIVE_CONSTRAINT_WORDS = {
    "don",
    "dont",
    "doesn",
    "doesnt",
    "no",
    "not",
}
BM25_K1 = 1.5
BM25_B = 0.75
WEEKDAY_NAMES = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
ORDINALS = ("first", "second", "third", "fourth")
WEEKDAY_ALIASES = {
    "mon": "monday",
    "monday": "monday",
    "tue": "tuesday",
    "tues": "tuesday",
    "tuesday": "tuesday",
    "wed": "wednesday",
    "weds": "wednesday",
    "wednesday": "wednesday",
    "thu": "thursday",
    "thur": "thursday",
    "thurs": "thursday",
    "thursday": "thursday",
    "fri": "friday",
    "friday": "friday",
    "sat": "saturday",
    "saturday": "saturday",
    "sun": "sunday",
    "sunday": "sunday",
}


@dataclass(frozen=True)
class CatalogSearchEntry:
    product: CandyProduct
    token_counts: Counter[str]
    length: int


class CandyCatalogService:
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

    def has_search_terms(self, query: str) -> bool:
        return bool(self.product_search_tokens(query))

    def is_available_on(self, product: CandyProduct, target_date: date) -> bool:
        if product.pickup_available is False or (product.stock_quantity or 0) <= 0:
            return False

        availability = product.availability

        if availability.cadence == "daily":
            return True

        if availability.cadence == "weekly":
            return self._made_within_pickup_window(availability, target_date)

        if availability.cadence == "monthly":
            return self._matches_monthly_rule(availability, target_date)

        return False

    def is_available_on_weekday(self, product: CandyProduct, weekday: str) -> bool:
        normalized_weekday = self.normalize_weekday(weekday)

        if normalized_weekday is None:
            return False

        if product.pickup_available is False or (product.stock_quantity or 0) <= 0:
            return False

        availability = product.availability

        if availability.cadence == "daily":
            return True

        if availability.cadence == "weekly":
            return normalized_weekday in self._normalized_weekdays(availability.made_on)

        return False

    def availability_summary(
        self,
        product: CandyProduct,
        from_date: date | None = None,
    ) -> str:
        if product.pickup_available is False or (product.stock_quantity or 0) <= 0:
            return "Not currently made for pickup"

        availability = product.availability

        if availability.cadence == "daily":
            return "Made fresh every day"

        if availability.cadence == "paused":
            return "Production paused, not available for pickup"

        if availability.cadence == "weekly" and availability.made_on:
            weekdays = self._normalized_weekdays(availability.made_on)
            return f"Made on {', '.join(day.title() for day in weekdays)}"

        if availability.cadence == "monthly" and availability.monthly_rule:
            rule = availability.monthly_rule
            return (
                f"Rare batch on the {rule.ordinal} {rule.weekday.title()} of each month"
            )

        next_date = self.next_available_date(product, from_date or date.today())
        if next_date:
            return f"Next made on {next_date.isoformat()}"

        return "Schedule varies"

    def next_available_date(
        self,
        product: CandyProduct,
        from_date: date,
        horizon_days: int = 62,
    ) -> date | None:
        for day_offset in range(horizon_days + 1):
            candidate = from_date + timedelta(days=day_offset)

            if self.is_available_on(product, candidate):
                return candidate

        return None

    def normalize_weekday(self, weekday: str | None) -> str | None:
        if not weekday:
            return None

        return WEEKDAY_ALIASES.get(weekday.strip().casefold())

    def product_search_tokens(self, query: str) -> set[str]:
        excluded_allergens = self.extract_excluded_allergens(query)
        return self._tokenize(query) - excluded_allergens

    def extract_excluded_allergens(self, query: str) -> set[str]:
        tokens = self._raw_tokens(query)
        has_constraint = bool(tokens & ALLERGEN_CONSTRAINT_WORDS) or (
            "contain" in tokens and bool(tokens & NEGATIVE_CONSTRAINT_WORDS)
        )

        if not has_constraint:
            return set()

        excluded_allergens: set[str] = set()

        for token in tokens:
            excluded_allergens.update(ALLERGEN_ALIASES.get(token, set()))

        return excluded_allergens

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

    def _has_excluded_allergen(
        self,
        product: CandyProduct,
        excluded_allergens: set[str],
    ) -> bool:
        if not excluded_allergens:
            return False

        product_allergen_tokens = self._tokenize(
            " ".join(product.allergens + product.traces)
        )
        return bool(product_allergen_tokens & excluded_allergens)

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

    def _tokenize(self, text: str) -> set[str]:
        return {
            token
            for token in self._raw_tokens(text)
            if len(token) >= 3 and token not in STOP_WORDS
        }

    def _raw_tokens(self, text: str) -> set[str]:
        normalized_text = self._normalize_text(text)
        tokens = set()

        for match in TOKEN_PATTERN.finditer(normalized_text):
            token = self._canonicalize_token(match.group(0))
            tokens.add(token)

        return tokens

    def _canonicalize_token(self, token: str) -> str:
        if token.endswith("ies") and len(token) > 4:
            token = f"{token[:-3]}y"
        elif token.endswith("s") and not token.endswith("ss") and len(token) > 3:
            token = token[:-1]

        return TOKEN_ALIASES.get(token, token)

    def _normalize_text(self, text: str) -> str:
        normalized = unicodedata.normalize("NFKD", text.casefold())
        return normalized.encode("ascii", "ignore").decode("ascii")

    def _normalized_weekdays(self, weekdays: list[str]) -> list[str]:
        normalized_weekdays: list[str] = []

        for weekday in weekdays:
            normalized_weekday = self.normalize_weekday(weekday)

            if normalized_weekday and normalized_weekday not in normalized_weekdays:
                normalized_weekdays.append(normalized_weekday)

        return normalized_weekdays

    def _made_within_pickup_window(
        self,
        availability: CandyAvailability,
        pickup_date: date,
    ) -> bool:
        """Whether a batch made on a `made_on` weekday can still be picked up.

        A batch can be collected on its production day and for
        `pickup_window_days - 1` days after it.
        """
        made_on = set(self._normalized_weekdays(availability.made_on))
        production_days = (
            pickup_date - timedelta(days=offset)
            for offset in range(availability.pickup_window_days)
        )
        return any(WEEKDAY_NAMES[day.weekday()] in made_on for day in production_days)

    def _matches_monthly_rule(
        self,
        availability: CandyAvailability,
        pickup_date: date,
    ) -> bool:
        """Whether the date is the rule's nth weekday, e.g. the second Tuesday."""
        rule = availability.monthly_rule
        if rule is None:
            return False

        if WEEKDAY_NAMES[pickup_date.weekday()] != self.normalize_weekday(rule.weekday):
            return False

        nth_weekday_of_month = (pickup_date.day - 1) // 7
        return nth_weekday_of_month < len(ORDINALS) and (
            ORDINALS[nth_weekday_of_month] == rule.ordinal
        )


@lru_cache
def get_candy_catalog() -> CandyCatalog:
    return CandyCatalog.model_validate(json.loads(CATALOG_PATH.read_text()))


@lru_cache
def get_candy_catalog_service() -> CandyCatalogService:
    return CandyCatalogService(get_candy_catalog())
