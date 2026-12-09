import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from app.logging_config import log_trace_event
from app.schemas import (
    CandyAvailability,
    CandyCatalog,
    CandyMonthlyAvailabilityRule,
    CandyProduct,
)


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
WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
ORDINALS = ("first", "second", "third", "fourth")
AVAILABILITY_THEMES = {
    "candy": ("small-batch", "crunch-set", "bonbon-fill", "bar-snap"),
    "caramel": ("slow-cook", "butter-pull", "salt-finish", "popcorn-glaze"),
    "chocolate": ("tempering", "ganache", "shelling", "wrapping"),
    "gum": ("chew-press", "almond-fold", "ribbon-roll", "cooling-rack"),
    "gummies": ("gel-set", "sugar-sand", "fruit-pour", "cord-cut"),
    "sour candy": ("acid-dust", "rope-pull", "crawler-cut", "citrus-blast"),
}


@dataclass(frozen=True)
class CatalogSearchEntry:
    product: CandyProduct
    token_counts: Counter[str]
    length: int


@dataclass(frozen=True)
class PickupAvailability:
    available: bool
    reason: str
    next_pickup_date: date | None


class CandyCatalogService:
    def __init__(self, catalog: CandyCatalog):
        self._catalog = catalog
        self._entries = tuple(self._build_entry(product) for product in catalog.products)
        self._products_by_id = {product.product_id: product for product in catalog.products}
        self._document_count = len(self._entries)
        self._average_document_length = (
            sum(entry.length for entry in self._entries) / self._document_count
            if self._document_count
            else 0
        )
        self._document_frequencies = self._build_document_frequencies()

    def build_context(
        self,
        query: str,
        limit: int = 5,
        trace_id: str | None = None,
        excluded_allergens: set[str] | None = None,
        excluded_product_ids: set[str] | None = None,
    ) -> str:
        excluded_allergens = excluded_allergens or set()
        excluded_product_ids = excluded_product_ids or set()
        products = self.find_relevant_products(
            query=query,
            limit=limit,
            trace_id=trace_id,
            excluded_allergens=excluded_allergens,
            excluded_product_ids=excluded_product_ids,
        )

        if not products:
            context = self._format_empty_context(
                excluded_allergens=excluded_allergens,
                excluded_product_ids=excluded_product_ids,
            )
            log_trace_event(
                "catalog.context.empty",
                trace_id=trace_id,
                query=query,
                excluded_allergens=sorted(excluded_allergens),
                excluded_product_ids=sorted(excluded_product_ids),
                context=context,
            )
            return context

        lines = [
            "Relevant catalog products:",
            "Use these products as available in-store inventory. If products are listed here, do not say no matching products are available.",
        ]
        if excluded_allergens:
            lines.append(
                f"Allergen constraints: exclude products containing {', '.join(sorted(excluded_allergens))}."
            )
        lines.extend(self._format_product(product) for product in products)
        context = "\n".join(lines)
        log_trace_event(
            "catalog.context.built",
            trace_id=trace_id,
            query=query,
            excluded_allergens=sorted(excluded_allergens),
            excluded_product_ids=sorted(excluded_product_ids),
            product_count=len(products),
            context=context,
        )
        return context

    def find_relevant_products(
        self,
        query: str,
        limit: int = 5,
        trace_id: str | None = None,
        excluded_allergens: set[str] | None = None,
        excluded_product_ids: set[str] | None = None,
    ) -> list[CandyProduct]:
        excluded_allergens = excluded_allergens or set()
        excluded_product_ids = excluded_product_ids or set()
        query_tokens = self._tokenize(query) - excluded_allergens
        scored_entries: list[tuple[float, CandyProduct]] = []

        for entry in self._entries:
            if entry.product.product_id in excluded_product_ids:
                continue

            if self._has_excluded_allergen(entry.product, excluded_allergens):
                continue

            score = self._score_entry(entry, query_tokens)

            if score > 0:
                scored_entries.append((score, entry.product))

        if not scored_entries and not query_tokens:
            products = self._fallback_products(
                limit,
                excluded_allergens=excluded_allergens,
                excluded_product_ids=excluded_product_ids,
            )
            self._log_search_results(
                trace_id=trace_id,
                query=query,
                query_tokens=query_tokens,
                excluded_allergens=excluded_allergens,
                excluded_product_ids=excluded_product_ids,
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
            limit=limit,
            fallback=False,
            scored_entries=selected_entries,
        )
        return [product for _, product in selected_entries]

    def has_search_terms(self, query: str) -> bool:
        return bool(self.product_search_tokens(query))

    def get_product(self, product_id: str) -> CandyProduct | None:
        return self._products_by_id.get(product_id)

    def pickup_availability(
        self,
        product: CandyProduct,
        pickup_date: date,
    ) -> PickupAvailability:
        if not product.pickup_available:
            return PickupAvailability(
                available=False,
                reason=f"{product.display_name} is not available for pickup.",
                next_pickup_date=None,
            )

        if (product.stock_quantity or 0) <= 0:
            return PickupAvailability(
                available=False,
                reason=f"{product.display_name} is currently out of stock.",
                next_pickup_date=None,
            )

        availability = self._availability_for_product(product)

        if self._is_available_on(availability, pickup_date):
            return PickupAvailability(available=True, reason="", next_pickup_date=pickup_date)

        next_pickup_date = self._next_pickup_date(availability, pickup_date)
        if next_pickup_date is None:
            return PickupAvailability(
                available=False,
                reason=f"{product.display_name} does not have a scheduled pickup date.",
                next_pickup_date=None,
            )

        return PickupAvailability(
            available=False,
            reason=(
                f"{product.display_name} is only available on "
                f"{self._availability_schedule_text(availability)}."
            ),
            next_pickup_date=next_pickup_date,
        )

    def pickup_status_text(self, product: CandyProduct, pickup_date: date) -> str:
        availability = self.pickup_availability(product, pickup_date)

        if availability.available:
            return "Yes"

        if availability.next_pickup_date is None:
            return "No"

        return f"No; next pickup {availability.next_pickup_date.isoformat()}"

    def availability_summary(self, product: CandyProduct) -> str:
        availability = self._availability_for_product(product)
        label = availability.batch_label

        if label:
            return label

        return self._availability_schedule_text(availability)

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
    ) -> list[CandyProduct]:
        excluded_allergens = excluded_allergens or set()
        excluded_product_ids = excluded_product_ids or set()
        products = [
            entry.product
            for entry in self._entries
            if (entry.product.stock_quantity or 0) > 0
            and entry.product.product_id not in excluded_product_ids
            and not self._has_excluded_allergen(entry.product, excluded_allergens)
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
                }
                for score, product in scored_entries
            ],
        )

    def _format_empty_context(
        self,
        *,
        excluded_allergens: set[str],
        excluded_product_ids: set[str],
    ) -> str:
        lines = [
            "Relevant catalog products:",
            "No matching catalog products were found after applying the current filters.",
        ]
        if excluded_allergens:
            lines.append(
                f"Allergen constraints: exclude products containing {', '.join(sorted(excluded_allergens))}."
            )
        if excluded_product_ids:
            lines.append(
                "Already shown products were excluded from this search, so do not repeat them."
            )
        return "\n".join(lines)

    def _format_product(self, product: CandyProduct) -> str:
        allergens = product.allergens + product.traces
        today = date.today()

        return "\n".join(
            [
                "[PRODUCT]",
                f"Product ID: {product.product_id}",
                f"Name: {product.display_name}",
                f"Brand: {product.brand or 'Unknown'}",
                f"Category: {product.category or 'Unknown'}",
                f"Price: {self._format_price(product.price_cents)}",
                f"Stock: {product.stock_quantity if product.stock_quantity is not None else 'Unknown'}",
                f"Aisle: {product.aisle or 'Unknown'}",
                f"Pickup: {self._format_yes_no(product.pickup_available)}",
                f"Available Today: {self.pickup_status_text(product, today)}",
                f"Made: {self.availability_summary(product)}",
                f"Next Pickup: {self._format_next_pickup(product, today)}",
                f"Allergens: {self._format_tags(allergens) if allergens else 'None listed'}",
                "[/PRODUCT]",
            ]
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

    def _format_price(self, price_cents: int | None) -> str:
        if price_cents is None:
            return "Unknown"

        return f"${price_cents / 100:.2f}"

    def _format_yes_no(self, value: bool | None) -> str:
        if value is None:
            return "Unknown"

        return "Yes" if value else "No"

    def _format_tags(self, tags: list[str]) -> str:
        formatted_tags = []

        for tag in tags:
            formatted_tag = self._format_tag(tag)

            if formatted_tag not in formatted_tags:
                formatted_tags.append(formatted_tag)

        return ", ".join(formatted_tags)

    def _format_tag(self, tag: str) -> str:
        return tag.removeprefix("en:").replace("-", " ").title()

    def _format_next_pickup(self, product: CandyProduct, pickup_date: date) -> str:
        availability = self.pickup_availability(product, pickup_date)

        if availability.next_pickup_date is None:
            return "Unscheduled"

        return availability.next_pickup_date.isoformat()

    def _availability_for_product(self, product: CandyProduct) -> CandyAvailability:
        if product.availability is not None:
            return product.availability

        return self._simulate_availability(product)

    def _simulate_availability(self, product: CandyProduct) -> CandyAvailability:
        category = product.category or "candy"
        stock_quantity = product.stock_quantity or 0
        random_value = self._stable_random(product, "cadence") % 100

        if not product.pickup_available or stock_quantity <= 0:
            cadence = "paused"
        elif category in {"caramel", "sour candy"} and stock_quantity >= 20:
            cadence = "daily" if random_value < 45 else "weekly"
        elif category in {"chocolate", "gummies"}:
            cadence = (
                "daily"
                if random_value < 25
                else "weekly"
                if random_value < 82
                else "monthly"
            )
        else:
            cadence = (
                "daily"
                if random_value < 18
                else "weekly"
                if random_value < 78
                else "monthly"
            )

        themes = AVAILABILITY_THEMES.get(category, AVAILABILITY_THEMES["candy"])
        theme = themes[self._stable_random(product, "theme") % len(themes)]
        weekday = WEEKDAYS[self._stable_random(product, "weekday") % len(WEEKDAYS)]

        if cadence == "daily":
            return CandyAvailability(
                cadence="daily",
                made_on=list(WEEKDAYS),
                batch_label=f"{theme} daily batch",
            )

        if cadence == "monthly":
            ordinal = ORDINALS[self._stable_random(product, "ordinal") % len(ORDINALS)]
            return CandyAvailability(
                cadence="monthly",
                made_on=[weekday],
                monthly_rule=CandyMonthlyAvailabilityRule(
                    ordinal=ordinal,
                    weekday=weekday,
                ),
                batch_label=f"{ordinal} {weekday} {theme} drop",
            )

        return CandyAvailability(
            cadence=cadence,
            made_on=[weekday],
            batch_label=f"{weekday} {theme} batch"
            if cadence == "weekly"
            else f"paused; last known {weekday} {theme} run",
        )

    def _stable_random(self, product: CandyProduct, salt: str) -> int:
        source = f"{product.product_id}|{product.display_name}|{product.category}|{salt}"
        return int(sha256(source.encode("utf-8")).hexdigest()[:12], 16)

    def _is_available_on(self, availability: CandyAvailability, pickup_date: date) -> bool:
        if availability.cadence == "paused":
            return False

        if availability.cadence == "daily":
            return True

        if availability.cadence == "weekly":
            return self._date_in_window(
                pickup_date,
                availability.made_on,
                availability.pickup_window_days,
            )

        if availability.cadence == "monthly":
            return self._matches_monthly_rule(availability, pickup_date)

        return False

    def _date_in_window(
        self,
        pickup_date: date,
        made_on: list[str],
        pickup_window_days: int,
    ) -> bool:
        allowed_weekdays = {day.casefold() for day in made_on}
        for day_offset in range(max(pickup_window_days, 1)):
            production_date = pickup_date - timedelta(days=day_offset)
            if WEEKDAYS[production_date.weekday()] in allowed_weekdays:
                return True

        return False

    def _matches_monthly_rule(
        self,
        availability: CandyAvailability,
        pickup_date: date,
    ) -> bool:
        monthly_rule = availability.monthly_rule
        if monthly_rule is None:
            return False

        if WEEKDAYS[pickup_date.weekday()] != monthly_rule.weekday.casefold():
            return False

        ordinal_index = (pickup_date.day - 1) // 7
        if ordinal_index >= len(ORDINALS):
            return False

        return ORDINALS[ordinal_index] == monthly_rule.ordinal

    def _next_pickup_date(
        self,
        availability: CandyAvailability,
        start_date: date,
    ) -> date | None:
        for day_offset in range(366):
            candidate_date = start_date + timedelta(days=day_offset)
            if self._is_available_on(availability, candidate_date):
                return candidate_date

        return None

    def _availability_schedule_text(self, availability: CandyAvailability) -> str:
        if availability.cadence == "daily":
            return "every day"

        if availability.cadence == "weekly":
            return ", ".join(day.title() for day in availability.made_on)

        if availability.cadence == "monthly" and availability.monthly_rule is not None:
            return (
                f"the {availability.monthly_rule.ordinal} "
                f"{availability.monthly_rule.weekday.title()} of each month"
            )

        return "no current production schedule"

    def _canonicalize_token(self, token: str) -> str:
        if token.endswith("ies") and len(token) > 4:
            token = f"{token[:-3]}y"
        elif token.endswith("s") and not token.endswith("ss") and len(token) > 3:
            token = token[:-1]

        return TOKEN_ALIASES.get(token, token)

    def _normalize_text(self, text: str) -> str:
        normalized = unicodedata.normalize("NFKD", text.casefold())
        return normalized.encode("ascii", "ignore").decode("ascii")


@lru_cache
def get_candy_catalog() -> CandyCatalog:
    return CandyCatalog.model_validate(json.loads(CATALOG_PATH.read_text()))


@lru_cache
def get_candy_catalog_service() -> CandyCatalogService:
    return CandyCatalogService(get_candy_catalog())
