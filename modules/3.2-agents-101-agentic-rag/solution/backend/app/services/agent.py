from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from uuid import uuid4

from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry, PromptedOutput, RunContext

from app.config import Settings, get_settings
from app.logging_config import log_trace_event
from app.schemas import (
    CartItem,
    CartState,
    ChatAction,
    ChatRequest,
    ChatResponse,
    ChatTurn,
    OrderItem,
    OrderResponse,
    PendingBooking,
    ProductSummary,
)
from app.schemas.catalog import CandyProduct
from app.services.catalog import get_catalog_service
from app.services.catalog_base import BaseCatalogService
from app.services.llm import build_chat_model
from app.services.observability import trace_observation, propagate_session


RECENT_TURN_COUNT = 6


class AgentReply(BaseModel):
    """Final assistant response for the candy shop UI."""

    reply: str = Field(description="Concise natural-language answer for the user.")
    product_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Catalog product IDs to display as product cards. Leave empty when the "
            "conversation should continue without showing product cards."
        ),
    )


class ToolResult(BaseModel):
    ok: bool
    message: str
    cart: CartState | None = None
    pending_booking: PendingBooking | None = None
    order: OrderResponse | None = None


@dataclass
class CandySession:
    session_id: str
    cart: dict[str, int] = field(default_factory=dict)
    pending_booking_date: date | None = None
    order: OrderResponse | None = None
    transcript: list[ChatTurn] = field(default_factory=list)
    last_search_query: str | None = None
    shown_product_ids: set[str] = field(default_factory=set)


@dataclass
class AgentDeps:
    catalog_service: BaseCatalogService
    session: CandySession
    today: date
    trace_id: str
    current_user_text: str = ""
    available_product_ids: set[str] = field(default_factory=set)
    searched_products: dict[str, ProductSummary] = field(default_factory=dict)
    output_verification_attempted: bool = False


_SESSIONS: dict[str, CandySession] = {}


AGENT_INSTRUCTIONS = """
You are Candy Counter, a friendly candy shop assistant.

Use tools for every real action:
- Search the catalog before naming or recommending specific products.
- Add, update, or remove cart items with cart tools.
- Prepare a booking before final booking.
- Confirm booking only when there is already a pending booking and the latest user input explicitly confirms it.
- When the user asks for pickup, pickup-ready, available for pickup, or items they can collect, call search_catalog with pickup_available_only=True.
- When the user asks what is available on a specific date, pass that date as available_on.
- When the user asks what is made on a weekday without a specific date, pass the weekday as available_weekday.
- Use Today from the prompt to resolve relative dates and weekdays when the user means the next matching date.

Do not rush into product search. First determine the user's intent:
- If the user is vague, exploratory, choosing a gift, planning an occasion, or describing preferences, converse naturally and ask at most one useful follow-up question.
- If the user clearly asks to see options, compare products, check availability, buy something specific, add to cart, or continue a previous product search, then use tools.
- If the user has provided enough constraints that product suggestions would be genuinely useful, you may search and show product cards.
- If you search only to understand availability but the user has not asked to browse products yet, summarize briefly and leave product_ids empty.

Never invent product IDs, stock, prices, pickup availability, orders, or cart state.
When showing product cards, put only product IDs returned by search_catalog in product_ids. Showing product cards is optional.
Search results can contain noisy catalog classifications. Before showing cards, verify that each product clearly matches the user's current intent from its name, brand, category, labels, allergens, and the conversation. Drop products that only weakly match or introduce unrelated concepts the user did not ask for.
Use the newest message or typed UI action as authoritative. Treat recent conversation as more important than earlier conversation.
Keep replies warm and concise.
"""


candy_agent = Agent(
    output_type=PromptedOutput(AgentReply),
    deps_type=AgentDeps,
    instructions=AGENT_INSTRUCTIONS,
    defer_model_check=True,
)


@candy_agent.output_validator
def verify_agent_output(ctx: RunContext[AgentDeps], output: AgentReply) -> AgentReply:
    selected_products = [
        ctx.deps.searched_products[product_id]
        for product_id in output.product_ids
        if product_id in ctx.deps.searched_products
    ]
    missing_product_ids = [
        product_id
        for product_id in output.product_ids
        if product_id not in ctx.deps.available_product_ids
    ]

    if missing_product_ids:
        raise ModelRetry(
            "Some product_ids were not returned by search_catalog in this run. "
            f"Remove these product_ids: {missing_product_ids}."
        )

    if selected_products and not ctx.deps.output_verification_attempted:
        ctx.deps.output_verification_attempted = True
        raise ModelRetry(
            "Verify the product cards before responding. The user should only see products "
            "that clearly match their latest intent. It is okay to return product_ids=[] and "
            "continue the conversation instead of showing cards. Remove products that only "
            "weakly match, appear to be catalog noise, or introduce unrelated concepts the "
            "user did not ask for.\n\n"
            f"Latest user intent: {ctx.deps.current_user_text}\n"
            "Selected products to verify:\n"
            f"{json.dumps([product.model_dump(mode='json') for product in selected_products], indent=2)}"
        )

    return output


def product_to_summary(
    product: CandyProduct,
    catalog_service: BaseCatalogService,
    from_date: date,
) -> ProductSummary:
    meta = catalog_service.retrieval_meta(product.product_id) or {}
    return ProductSummary(
        product_id=product.product_id,
        name=product.display_name,
        brand=product.brand,
        category=product.category,
        availability_cadence=product.availability.cadence,
        availability_summary=catalog_service.availability_summary(product, from_date),
        next_available_date=catalog_service.next_available_date(product, from_date),
        price_cents=product.price_cents,
        price=format_price(product.price_cents),
        stock_quantity=product.stock_quantity,
        aisle=product.aisle,
        pickup_available=product.pickup_available,
        allergens=format_unique_tags(product.allergens + product.traces),
        retrieval_method=meta.get("method"),
        rrf_score=meta.get("rrf_score"),
        rerank_score=meta.get("rerank_score"),
    )


def format_price(price_cents: int | None) -> str | None:
    if price_cents is None:
        return None

    return f"${price_cents / 100:.2f}"


def format_unique_tags(tags: list[str]) -> list[str]:
    formatted_tags: list[str] = []

    for tag in tags:
        formatted_tag = tag.removeprefix("en:").replace("-", " ").title()

        if formatted_tag not in formatted_tags:
            formatted_tags.append(formatted_tag)

    return formatted_tags


def get_session(session_id: str | None) -> CandySession:
    if session_id and session_id in _SESSIONS:
        return _SESSIONS[session_id]

    session = CandySession(session_id=session_id or uuid4().hex)
    _SESSIONS[session.session_id] = session
    return session


def cart_state(session: CandySession, catalog_service: BaseCatalogService) -> CartState:
    items: list[CartItem] = []

    for product_id, quantity in session.cart.items():
        product = catalog_service.get_product(product_id)

        if product is None:
            continue

        items.append(
            CartItem(
                product_id=product.product_id,
                name=product.display_name,
                quantity=quantity,
                availability_summary=catalog_service.availability_summary(
                    product,
                    date.today(),
                ),
                next_available_date=catalog_service.next_available_date(
                    product,
                    date.today(),
                ),
                price_cents=product.price_cents,
                price=format_price(product.price_cents),
                stock_quantity=product.stock_quantity,
            )
        )

    return CartState(
        items=items,
        total_items=sum(item.quantity for item in items),
    )


def pending_booking_state(
    session: CandySession,
    catalog_service: BaseCatalogService,
) -> PendingBooking | None:
    if session.pending_booking_date is None:
        return None

    cart = cart_state(session, catalog_service)
    return PendingBooking(
        pickup_date=session.pending_booking_date,
        items=cart.items,
        total_items=cart.total_items,
    )


def validate_cart(
    session: CandySession,
    catalog_service: BaseCatalogService,
    pickup_date: date | None = None,
) -> str | None:
    if not session.cart:
        return "Your pickup order is empty."

    for product_id, quantity in session.cart.items():
        product = catalog_service.get_product(product_id)

        if product is None:
            return f"Product {product_id} is no longer in the catalog."

        if product.pickup_available is False:
            return f"{product.display_name} is not available for pickup."

        if pickup_date and not catalog_service.is_available_on(product, pickup_date):
            next_available_date = catalog_service.next_available_date(
                product,
                pickup_date,
            )
            next_available_text = (
                f" Next available date: {next_available_date.isoformat()}."
                if next_available_date
                else ""
            )
            return (
                f"{product.display_name} is not made for pickup on "
                f"{pickup_date.isoformat()}.{next_available_text}"
            )

        if quantity < 1:
            return f"{product.display_name} needs a quantity of at least 1."

        if product.stock_quantity is not None and quantity > product.stock_quantity:
            return f"Only {product.stock_quantity} {product.display_name} are in stock."

    return None


def action_to_text(action: ChatAction) -> str:
    if action.type == "add_to_cart":
        return f"Add product {action.product_id} to the cart."
    if action.type == "update_quantity":
        return f"Set product {action.product_id} quantity to {action.quantity}."
    if action.type == "remove_from_cart":
        return f"Remove product {action.product_id} from the cart."
    if action.type == "prepare_booking":
        return f"Prepare pickup booking for {action.pickup_date}."
    if action.type == "confirm_booking":
        return "Confirm the pending pickup booking."

    return action.type


def build_prompt(payload: ChatRequest, session: CandySession, deps: AgentDeps) -> str:
    current_message = payload.message.strip()
    action_text = action_to_text(payload.action) if payload.action else None
    session_state = {
        "cart": cart_state(session, deps.catalog_service).model_dump(mode="json"),
        "pending_booking": (
            pending_booking_state(session, deps.catalog_service).model_dump(mode="json")
            if pending_booking_state(session, deps.catalog_service)
            else None
        ),
        "last_search_query": session.last_search_query,
        "shown_product_ids": sorted(session.shown_product_ids),
        "today": deps.today.isoformat(),
    }
    recent_turns = session.transcript[-RECENT_TURN_COUNT:]
    earlier_turns = session.transcript[:-RECENT_TURN_COUNT]

    return "\n\n".join(
        [
            f"Today: {deps.today.isoformat()}",
            f"Current user message: {current_message or '(none)'}",
            f"Typed UI action: {action_text or '(none)'}",
            "Current session state JSON:",
            json.dumps(session_state, indent=2),
            "Recent conversation, highest relevance:",
            json.dumps([turn.model_dump() for turn in recent_turns], indent=2),
            "Earlier conversation, lower relevance:",
            json.dumps([turn.model_dump() for turn in earlier_turns], indent=2),
        ]
    )


@candy_agent.tool
def search_catalog(
    ctx: RunContext[AgentDeps],
    query: str,
    limit: int = 5,
    excluded_allergens: list[str] | None = None,
    exclude_already_shown: bool = False,
    pickup_available_only: bool = False,
    available_on: date | None = None,
    available_weekday: str | None = None,
) -> list[ProductSummary]:
    """Search candy inventory and return matching products.

    Set pickup_available_only to true when the user only wants products available
    for pickup. Set available_on for exact-date availability checks, or
    available_weekday for weekday-only questions such as "what is made on Friday?"
    """

    with trace_observation(
        name="tool-search-catalog",
        as_type="tool",
        input={
            "query": query,
            "limit": limit,
            "excluded_allergens": excluded_allergens,
            "exclude_already_shown": exclude_already_shown,
            "pickup_available_only": pickup_available_only,
            "available_on": available_on.isoformat() if available_on else None,
            "available_weekday": available_weekday
        }
    ) as tool_span:
        session = ctx.deps.session
        normalized_query = query.strip()
        normalized_weekday = ctx.deps.catalog_service.normalize_weekday(available_weekday)
        effective_available_on = available_on

        if pickup_available_only and effective_available_on is None and normalized_weekday is None:
            effective_available_on = ctx.deps.today

        if not exclude_already_shown and normalized_query.casefold() != (
            session.last_search_query or ""
        ).casefold():
            session.shown_product_ids.clear()

        excluded_product_ids = session.shown_product_ids if exclude_already_shown else set()
        search_limit = max(1, min(limit, 40))
        products = ctx.deps.catalog_service.find_relevant_products(
            query=normalized_query,
            limit=search_limit,
            trace_id=ctx.deps.trace_id,
            excluded_allergens=set(excluded_allergens or []),
            excluded_product_ids=excluded_product_ids,
            available_on=effective_available_on,
            available_weekday=normalized_weekday,
        )
        if pickup_available_only:
            products = [
                product
                for product in products
                if product.pickup_available is True
            ][:search_limit]

        product_ids = {product.product_id for product in products}
        session.last_search_query = normalized_query
        ctx.deps.available_product_ids.update(product_ids)
        summaries = [
            product_to_summary(
                product,
                ctx.deps.catalog_service,
                effective_available_on or ctx.deps.today,
            )
            for product in products
        ]
        ctx.deps.searched_products.update(
            {summary.product_id: summary for summary in summaries}
        )
        if tool_span:
            tool_span.update(output=[s.model_dump(mode="json") for s in summaries])
        return summaries


@candy_agent.tool
def add_to_cart(
    ctx: RunContext[AgentDeps],
    product_id: str,
    quantity: int = 1,
) -> ToolResult:
    """Add a product to the pickup cart."""

    with trace_observation(
        name="tool-add-to-cart",
        as_type="tool",
        input={"product_id": product_id, "quantity": quantity}
    ) as tool_span:
        product = ctx.deps.catalog_service.get_product(product_id)

        if product is None:
            res = ToolResult(ok=False, message="Unknown product ID.")
            if tool_span:
                tool_span.update(output=res.model_dump(mode="json"))
            return res

        if product.pickup_available is False:
            res = ToolResult(ok=False, message=f"{product.display_name} is not available for pickup.")
            if tool_span:
                tool_span.update(output=res.model_dump(mode="json"))
            return res

        next_quantity = ctx.deps.session.cart.get(product_id, 0) + max(quantity, 1)

        if product.stock_quantity is not None and next_quantity > product.stock_quantity:
            res = ToolResult(
                ok=False,
                message=f"Only {product.stock_quantity} {product.display_name} are in stock.",
            )
            if tool_span:
                tool_span.update(output=res.model_dump(mode="json"))
            return res

        ctx.deps.session.cart[product_id] = min(next_quantity, 99)
        ctx.deps.session.pending_booking_date = None
        ctx.deps.session.order = None
        res = ToolResult(
            ok=True,
            message="Cart updated.",
            cart=cart_state(ctx.deps.session, ctx.deps.catalog_service),
        )
        if tool_span:
            tool_span.update(output=res.model_dump(mode="json"))
        return res


@candy_agent.tool
def update_cart_quantity(
    ctx: RunContext[AgentDeps],
    product_id: str,
    quantity: int,
) -> ToolResult:
    """Set the exact quantity for a product already in the pickup cart."""

    with trace_observation(
        name="tool-update-cart-quantity",
        as_type="tool",
        input={"product_id": product_id, "quantity": quantity}
    ) as tool_span:
        product = ctx.deps.catalog_service.get_product(product_id)

        if product is None:
            res = ToolResult(ok=False, message="Unknown product ID.")
            if tool_span:
                tool_span.update(output=res.model_dump(mode="json"))
            return res

        if product.pickup_available is False:
            res = ToolResult(ok=False, message=f"{product.display_name} is not available for pickup.")
            if tool_span:
                tool_span.update(output=res.model_dump(mode="json"))
            return res

        if quantity < 1:
            ctx.deps.session.cart.pop(product_id, None)
        elif product.stock_quantity is not None and quantity > product.stock_quantity:
            res = ToolResult(
                ok=False,
                message=f"Only {product.stock_quantity} {product.display_name} are in stock.",
            )
            if tool_span:
                tool_span.update(output=res.model_dump(mode="json"))
            return res
        else:
            ctx.deps.session.cart[product_id] = min(quantity, 99)

        ctx.deps.session.pending_booking_date = None
        ctx.deps.session.order = None
        res = ToolResult(
            ok=True,
            message="Cart updated.",
            cart=cart_state(ctx.deps.session, ctx.deps.catalog_service),
        )
        if tool_span:
            tool_span.update(output=res.model_dump(mode="json"))
        return res


@candy_agent.tool
def remove_from_cart(ctx: RunContext[AgentDeps], product_id: str) -> ToolResult:
    """Remove a product from the pickup cart."""

    with trace_observation(
        name="tool-remove-from-cart",
        as_type="tool",
        input={"product_id": product_id}
    ) as tool_span:
        ctx.deps.session.cart.pop(product_id, None)
        ctx.deps.session.pending_booking_date = None
        ctx.deps.session.order = None
        res = ToolResult(
            ok=True,
            message="Cart updated.",
            cart=cart_state(ctx.deps.session, ctx.deps.catalog_service),
        )
        if tool_span:
            tool_span.update(output=res.model_dump(mode="json"))
        return res


@candy_agent.tool
def prepare_booking(ctx: RunContext[AgentDeps], pickup_date: date) -> ToolResult:
    """Prepare a pickup booking that still requires explicit user confirmation."""

    with trace_observation(
        name="tool-prepare-booking",
        as_type="tool",
        input={"pickup_date": pickup_date.isoformat()}
    ) as tool_span:
        if pickup_date < ctx.deps.today:
            res = ToolResult(ok=False, message="Pickup date cannot be in the past.")
            if tool_span:
                tool_span.update(output=res.model_dump(mode="json"))
            return res

        cart_error = validate_cart(
            ctx.deps.session,
            ctx.deps.catalog_service,
            pickup_date=pickup_date,
        )

        if cart_error:
            res = ToolResult(ok=False, message=cart_error)
            if tool_span:
                tool_span.update(output=res.model_dump(mode="json"))
            return res

        ctx.deps.session.pending_booking_date = pickup_date
        pending_booking = pending_booking_state(ctx.deps.session, ctx.deps.catalog_service)
        res = ToolResult(
            ok=True,
            message="Pending booking prepared.",
            pending_booking=pending_booking,
        )
        if tool_span:
            tool_span.update(output=res.model_dump(mode="json"))
        return res


@candy_agent.tool
def confirm_booking(ctx: RunContext[AgentDeps]) -> ToolResult:
    """Confirm the pending pickup booking and create an order."""

    with trace_observation(
        name="tool-confirm-booking",
        as_type="tool",
        input={}
    ) as tool_span:
        if ctx.deps.session.pending_booking_date is None:
            res = ToolResult(ok=False, message="There is no pending booking to confirm.")
            if tool_span:
                tool_span.update(output=res.model_dump(mode="json"))
            return res

        cart_error = validate_cart(
            ctx.deps.session,
            ctx.deps.catalog_service,
            pickup_date=ctx.deps.session.pending_booking_date,
        )

        if cart_error:
            res = ToolResult(ok=False, message=cart_error)
            if tool_span:
                tool_span.update(output=res.model_dump(mode="json"))
            return res

        cart = cart_state(ctx.deps.session, ctx.deps.catalog_service)
        order = OrderResponse(
            order_id=f"CS-{uuid4().hex[:12].upper()}",
            pickup_date=ctx.deps.session.pending_booking_date,
            items=[
                OrderItem(
                    product_id=item.product_id,
                    name=item.name,
                    quantity=item.quantity,
                )
                for item in cart.items
            ],
            status="confirmed",
        )
        ctx.deps.session.order = order
        ctx.deps.session.cart.clear()
        ctx.deps.session.pending_booking_date = None
        res = ToolResult(ok=True, message="Order confirmed.", order=order)
        if tool_span:
            tool_span.update(output=res.model_dump(mode="json"))
        return res


class CandyAgentService:
    def __init__(self, settings: Settings, catalog_service: BaseCatalogService):
        self._settings = settings
        self._catalog_service = catalog_service

    def generate_reply(self, payload: ChatRequest) -> ChatResponse:
        trace_id = uuid4().hex[:12]
        session = get_session(payload.session_id)
        azure_settings = self._settings.azure_openai
        log_trace_event(
            "agent.request",
            trace_id=trace_id,
            model=azure_settings.deployment,
            session_id=session.session_id,
            payload=payload.model_dump(mode="json"),
        )

        if (
            not azure_settings.is_configured
            or azure_settings.api_key is None
            or azure_settings.endpoint is None
            or azure_settings.deployment is None
        ):
            raise RuntimeError(
                "Azure OpenAI is not configured. Set AZURE_OPENAI_API_KEY, "
                "AZURE_OPENAI_ENDPOINT, and AZURE_OPENAI_DEPLOYMENT in backend/.env.",
            )

        with propagate_session(session_id=session.session_id):
            with trace_observation(
                name="chat-reply",
                as_type="span",
                input=payload.model_dump(mode="json")
            ) as span:
                deps = AgentDeps(
                    catalog_service=self._catalog_service,
                    session=session,
                    today=date.today(),
                    trace_id=trace_id,
                    current_user_text=payload.message.strip()
                    or (action_to_text(payload.action) if payload.action else ""),
                )
                prompt = build_prompt(payload, session, deps)
                model = build_chat_model(azure_settings)
                
                with trace_observation(
                    name="pydantic-ai-agent-run",
                    as_type="span",
                    input=prompt
                ) as agent_span:
                    result = candy_agent.run_sync(prompt, deps=deps, model=model)
                    output: AgentReply = result.output
                    if agent_span:
                        agent_span.update(output=output.model_dump(mode="json"))

                products = self._hydrate_products(output.product_ids, deps)
                session.shown_product_ids.update(product.product_id for product in products)
                display_user_text = payload.message.strip()

                if not display_user_text and payload.action:
                    display_user_text = action_to_text(payload.action)

                if display_user_text:
                    session.transcript.append(ChatTurn(role="user", content=display_user_text))

                session.transcript.append(ChatTurn(role="assistant", content=output.reply))
                response = ChatResponse(
                    reply=output.reply,
                    model=azure_settings.deployment,
                    session_id=session.session_id,
                    products=products,
                    cart=cart_state(session, self._catalog_service),
                    pending_booking=pending_booking_state(session, self._catalog_service),
                    order=session.order,
                )
                log_trace_event(
                    "agent.response",
                    trace_id=trace_id,
                    session_id=session.session_id,
                    response=response.model_dump(mode="json"),
                )
                if span:
                    span.update(output=response.model_dump(mode="json"))
                return response

    def _hydrate_products(
        self,
        product_ids: list[str],
        deps: AgentDeps,
    ) -> list[ProductSummary]:
        products: list[ProductSummary] = []
        seen_product_ids: set[str] = set()

        for product_id in product_ids:
            if product_id in seen_product_ids:
                continue

            if product_id not in deps.available_product_ids:
                continue

            product = self._catalog_service.get_product(product_id)

            if product is None:
                continue

            products.append(product_to_summary(product, self._catalog_service, deps.today))
            seen_product_ids.add(product_id)

        return products


@lru_cache
def get_candy_agent_service() -> CandyAgentService:
    return CandyAgentService(get_settings(), get_catalog_service())
