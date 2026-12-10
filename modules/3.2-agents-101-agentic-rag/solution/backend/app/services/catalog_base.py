"""Shared catalog helpers used by both the in-memory and Postgres services.

These methods are index-independent: they operate purely on ``CandyProduct``
values plus the tokenisation/availability/allergen constants below. The
in-memory BM25 service and the Postgres hybrid service both inherit them so the
availability summaries, weekday handling, and allergen parsing behave
identically regardless of retrieval backend.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

from app.schemas import CandyProduct


TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
STOP_WORDS = {
    "i", "me", "my", "myself", "we", "our", "ours", "ourselves", "you", "your",
    "yours", "yourself", "yourselves", "he", "him", "his", "himself", "she",
    "her", "hers", "herself", "it", "its", "itself", "they", "them", "their",
    "theirs", "themselves", "what", "which", "who", "whom", "this", "that",
    "these", "those", "am", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "having", "do", "does", "did", "doing", "a", "an",
    "the", "and", "but", "if", "or", "because", "as", "until", "while", "of",
    "at", "by", "for", "with", "about", "against", "between", "into", "through",
    "during", "before", "after", "above", "below", "to", "from", "up", "down",
    "in", "out", "on", "off", "over", "under", "again", "further", "then",
    "once", "here", "hmm", "there", "when", "where", "why", "how", "all", "any",
    "both", "each", "few", "more", "most", "other", "some", "such", "no", "nor",
    "not", "only", "own", "same", "so", "than", "too", "very", "s", "t", "can",
    "will", "just", "don", "should", "now", "available", "allergic", "allergy",
    "also", "contain", "free", "like", "love", "need", "order", "option",
    "please", "show", "want", "would", "candy", "yes", "collect", "daily",
    "friday", "fresh", "made", "monday", "monthly", "pickup", "ready",
    "saturday", "sunday", "thursday", "today", "tomorrow", "tuesday",
    "wednesday", "weekly",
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
WEEKDAY_NAMES = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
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


class BaseCatalogService:
    """Availability, weekday, tokenisation and allergen helpers.

    Concrete services (in-memory BM25 and Postgres hybrid) implement
    ``find_relevant_products`` and ``get_product``; everything else here is
    shared. ``retrieval_meta`` exposes optional per-result ranking diagnostics
    (the in-memory backend has none).
    """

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
        raise NotImplementedError

    def get_product(self, product_id: str) -> CandyProduct | None:
        raise NotImplementedError

    def retrieval_meta(self, product_id: str) -> dict | None:
        return None

    def has_search_terms(self, query: str) -> bool:
        return bool(self.product_search_tokens(query))

    def is_available_on(self, product: CandyProduct, target_date: date) -> bool:
        if product.pickup_available is False or (product.stock_quantity or 0) <= 0:
            return False

        availability = product.availability
        cadence = availability.cadence.casefold()

        if cadence == "daily":
            return True

        if cadence == "weekly":
            weekday = WEEKDAY_NAMES[target_date.weekday()]
            return weekday in self._normalized_weekdays(availability.weekdays)

        if cadence == "monthly":
            if availability.monthly_rule:
                return self._check_monthly_rule(target_date, availability.monthly_rule)
            return target_date.day in set(availability.monthly_days)

        return product.pickup_available is not False

    def _check_monthly_rule(self, target_date: date, rule: dict) -> bool:
        expected_weekday = rule.get("weekday")
        if not expected_weekday:
            return False
        target_weekday_name = WEEKDAY_NAMES[target_date.weekday()]
        if target_weekday_name != expected_weekday.casefold():
            return False

        rule_ordinal = rule.get("ordinal")
        if not rule_ordinal:
            return False

        if isinstance(rule_ordinal, str) and rule_ordinal.casefold() == "last":
            next_week_date = target_date + timedelta(days=7)
            return next_week_date.month != target_date.month

        ordinal_map = {
            "first": 1, "1st": 1,
            "second": 2, "2nd": 2,
            "third": 3, "3rd": 3,
            "fourth": 4, "4th": 4,
            "fifth": 5, "5th": 5,
        }
        expected_ordinal = ordinal_map.get(rule_ordinal.casefold()) if isinstance(rule_ordinal, str) else rule_ordinal
        if expected_ordinal is None:
            return False

        actual_ordinal = (target_date.day - 1) // 7 + 1
        return actual_ordinal == expected_ordinal

    def is_available_on_weekday(self, product: CandyProduct, weekday: str) -> bool:
        normalized_weekday = self.normalize_weekday(weekday)

        if normalized_weekday is None:
            return False

        if product.pickup_available is False or (product.stock_quantity or 0) <= 0:
            return False

        availability = product.availability
        cadence = availability.cadence.casefold()

        if cadence == "daily":
            return True

        if cadence == "weekly":
            return normalized_weekday in self._normalized_weekdays(availability.weekdays)

        return False

    def availability_summary(
        self,
        product: CandyProduct,
        from_date: date | None = None,
    ) -> str:
        if product.pickup_available is False or (product.stock_quantity or 0) <= 0:
            return "Not currently made for pickup"

        if product.availability.description:
            return product.availability.description

        cadence = product.availability.cadence.casefold()
        weekdays = [
            weekday.title()
            for weekday in self._normalized_weekdays(product.availability.weekdays)
        ]

        if cadence == "daily":
            return "Made fresh every day"

        if cadence == "weekly" and weekdays:
            return f"Made on {', '.join(weekdays)}"

        if cadence == "monthly" and product.availability.monthly_days:
            days = ", ".join(
                self._format_ordinal(day)
                for day in sorted(product.availability.monthly_days)
            )
            return f"Rare batch on the {days} of each month"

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

    def _format_ordinal(self, day: int) -> str:
        if 10 <= day % 100 <= 20:
            suffix = "th"
        else:
            suffix = {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")

        return f"{day}{suffix}"
