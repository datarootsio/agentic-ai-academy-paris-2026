import re
from functools import lru_cache
from uuid import uuid4

from pydantic import BaseModel, Field
from pydantic_ai import Agent

from app.config import Settings, get_settings
from app.logging_config import log_trace_event
from app.schemas import ChatRequest, ChatResponse, ChatTurn
from app.services.azure_model import build_azure_model
from app.services.catalog import CandyCatalogService, get_candy_catalog_service

PRODUCT_BLOCK_PATTERN = re.compile(r"\[PRODUCT\][\s\S]*?\[/PRODUCT\]")
PRODUCT_ID_PATTERN = re.compile(r"^Product ID:\s*(?P<product_id>[^\n]+)", re.MULTILINE)
MORE_OPTION_WORDS = {"additional", "another", "else", "more"}

DEFAULT_SYSTEM_PROMPT = (
    "You are a friendly candy shop assistant helping the user choose and order candy. "
    "Be warm, concise, and helpful. Guide the user toward a candy order by asking useful "
    "follow-up questions about preferences like flavor, texture, sweetness, quantity, or "
    "occasion when needed. If the user already knows what they want, help them confirm the "
    "order clearly. Use the provided catalog facts when recommending products, prices, stock, "
    "pickup availability, production schedule, aisles, or allergens. Do not invent inventory "
    "details that are not in the catalog context. If relevant catalog products are provided, "
    "treat them as available matches and do not say there are no matching products. "
    "For the current answer, only recommend products from the current catalog context, not older "
    "product blocks in chat history. If allergen constraints are provided, never recommend products "
    "that contain those allergens. When the user asks for product options and catalog context contains "
    "products, list every product in the current catalog context. If the catalog context says no matching "
    "products were found, do not list products or repeat older product cards; explain that there are no more "
    "matching options for the current filters and ask one concise follow-up question. Do not switch to another "
    "category unless the user asks for alternatives. Put recommended products in the structured products output. "
    "Keep conversational text in intro and follow_up, without product blocks."
)


class CandyProductOutput(BaseModel):
    product_id: str = Field(min_length=1, description="Product ID from the catalog context.")
    name: str = Field(min_length=1, description="Product name from the catalog context.")
    brand: str = Field(description="Brand from the catalog context, or Unknown.")
    price: str = Field(description="Formatted price from the catalog context, or Unknown.")
    stock: str = Field(description="Stock quantity from the catalog context, or Unknown.")
    aisle: str = Field(description="Aisle from the catalog context, or Unknown.")
    pickup: str = Field(description="Pickup availability from the catalog context.")
    available_today: str = Field(
        default="Unknown",
        description="Availability for today's pickup date from the catalog context, or Unknown.",
    )
    made: str = Field(
        default="Unknown",
        description="Production schedule from the catalog context, or Unknown.",
    )
    next_pickup: str = Field(
        default="Unknown",
        description="Next pickup date from the catalog context, or Unknown.",
    )
    allergens: str = Field(description="Allergens from the catalog context, or None listed.")


class CandyAssistantOutput(BaseModel):
    intro: str = Field(default="", description="Conversational text before any product recommendations.")
    products: list[CandyProductOutput] = Field(default_factory=list)
    follow_up: str = Field(default="", description="Conversational text after any product recommendations.")


class AzureOpenAIService:
    def __init__(self, settings: Settings, catalog_service: CandyCatalogService):
        self._settings = settings
        self._catalog_service = catalog_service
        self._agent: Agent[None, CandyAssistantOutput] | None = None

    def generate_reply(self, payload: ChatRequest) -> ChatResponse:
        trace_id = uuid4().hex[:12]
        azure_settings = self._settings.azure_openai
        log_trace_event(
            "chat.request",
            trace_id=trace_id,
            model=azure_settings.model,
            payload=payload.model_dump(),
        )

        if not azure_settings.is_configured or azure_settings.api_key is None:
            log_trace_event(
                "chat.error",
                trace_id=trace_id,
                error="Azure OpenAI is not configured.",
            )
            raise RuntimeError(
                "Azure OpenAI is not configured. Set AZURE_OPENAI_API_KEY, "
                "AZURE_OPENAI_ENDPOINT, and AZURE_OPENAI_DEPLOYMENT in backend/.env.",
            )

        prompt = self._build_prompt(payload, trace_id=trace_id)

        try:
            response = self._get_agent().run_sync(prompt)
        except Exception as exc:
            log_trace_event(
                "chat.error",
                trace_id=trace_id,
                error_type=type(exc).__name__,
                error=str(exc),
            )
            raise

        reply_text = self._format_structured_output(response.output)
        log_trace_event(
            "chat.response",
            trace_id=trace_id,
            model=azure_settings.model,
            reply=reply_text,
        )

        if not reply_text:
            log_trace_event(
                "chat.error",
                trace_id=trace_id,
                error="Azure OpenAI returned an empty response.",
            )
            raise RuntimeError("Azure OpenAI returned an empty response.")

        return ChatResponse(reply=reply_text, model=azure_settings.model)

    def _build_prompt(self, payload: ChatRequest, trace_id: str | None = None) -> str:
        prompt_sections: list[str] = [f"System: {DEFAULT_SYSTEM_PROMPT}"]
        catalog_query = self._build_catalog_query(payload)
        excluded_allergens = self._build_allergen_constraints(payload)
        excluded_product_ids = self._build_excluded_product_ids(payload)
        log_trace_event(
            "chat.catalog_query",
            trace_id=trace_id,
            message=payload.message,
            history_count=len(payload.history),
            catalog_query=catalog_query,
            excluded_allergens=sorted(excluded_allergens),
            excluded_product_ids=sorted(excluded_product_ids),
        )
        catalog_context = self._catalog_service.build_context(
            catalog_query,
            trace_id=trace_id,
            excluded_allergens=excluded_allergens,
            excluded_product_ids=excluded_product_ids,
        )

        if catalog_context:
            prompt_sections.append(catalog_context)

        if payload.system_prompt:
            prompt_sections.append(f"System: {payload.system_prompt}")

        for turn in payload.history:
            prompt_sections.append(f"{turn.role.title()}: {self._format_history_content(turn)}")

        prompt_sections.append(f"User: {payload.message}")
        prompt = "\n\n".join(prompt_sections)
        log_trace_event(
            "chat.prompt",
            trace_id=trace_id,
            prompt=prompt,
        )
        return prompt

    def _build_catalog_query(self, payload: ChatRequest) -> str:
        if self._catalog_service.product_search_tokens(payload.message):
            return payload.message

        for turn in reversed(payload.history[-8:]):
            if (
                turn.role == "user"
                and self._catalog_service.product_search_tokens(turn.content)
            ):
                return turn.content

        return payload.message

    def _build_allergen_constraints(self, payload: ChatRequest) -> set[str]:
        excluded_allergens = set()

        for turn in payload.history[-8:]:
            if turn.role == "user":
                excluded_allergens.update(
                    self._catalog_service.extract_excluded_allergens(turn.content)
                )

        excluded_allergens.update(
            self._catalog_service.extract_excluded_allergens(payload.message)
        )
        return excluded_allergens

    def _build_excluded_product_ids(self, payload: ChatRequest) -> set[str]:
        if not self._is_more_options_request(payload.message):
            return set()

        product_ids: set[str] = set()
        for turn in payload.history[-8:]:
            if turn.role != "assistant":
                continue
            product_ids.update(
                match.group("product_id").strip()
                for match in PRODUCT_ID_PATTERN.finditer(turn.content)
            )
        return product_ids

    def _is_more_options_request(self, message: str) -> bool:
        tokens = set(re.findall(r"[a-z0-9]+", message.casefold()))
        return bool(tokens & MORE_OPTION_WORDS)

    def _format_history_content(self, turn: ChatTurn) -> str:
        if turn.role != "assistant":
            return turn.content

        content = PRODUCT_BLOCK_PATTERN.sub("[previous product cards omitted]", turn.content)
        return re.sub(r"\n{3,}", "\n\n", content).strip()

    def _format_structured_output(self, output: CandyAssistantOutput) -> str:
        sections = [
            output.intro.strip(),
            "\n\n".join(self._format_product_output(product) for product in output.products),
            output.follow_up.strip(),
        ]
        return "\n\n".join(section for section in sections if section).strip()

    def _format_product_output(self, product: CandyProductOutput) -> str:
        return "\n".join(
            [
                "[PRODUCT]",
                f"Product ID: {product.product_id}",
                f"Name: {product.name}",
                f"Brand: {product.brand}",
                f"Price: {product.price}",
                f"Stock: {product.stock}",
                f"Aisle: {product.aisle}",
                f"Pickup: {product.pickup}",
                f"Available Today: {product.available_today}",
                f"Made: {product.made}",
                f"Next Pickup: {product.next_pickup}",
                f"Allergens: {product.allergens}",
                "[/PRODUCT]",
            ]
        )

    def _get_agent(self) -> Agent[None, CandyAssistantOutput]:
        if self._agent is None:
            model = build_azure_model(self._settings.azure_openai)
            self._agent = Agent(model, output_type=CandyAssistantOutput)

        return self._agent


@lru_cache
def get_azure_openai_service() -> AzureOpenAIService:
    return AzureOpenAIService(get_settings(), get_candy_catalog_service())
