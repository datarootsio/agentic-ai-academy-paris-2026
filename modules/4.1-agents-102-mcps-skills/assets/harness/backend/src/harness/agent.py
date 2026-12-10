"""Build the harness agent: a small-context Azure model + the mounted toolsets.

The ``code_mode`` flag is the second fix. With it on, the selected tools are
wrapped in a ``run_code`` sandbox (pydantic-ai-harness ``CodeMode`` over Monty):
the model writes Python that calls tools, filters, and aggregates, and only the
*answer* returns — so a whole-table tool result never enters context.
"""

from __future__ import annotations

from textwrap import dedent

from openai.types import responses
from pydantic_ai import Agent, ToolDefinition
from pydantic_ai.models import Model
from pydantic_ai.models.openai import (
    OpenAIResponsesModel,
    OpenAIResponsesModelSettings,
)
from pydantic_ai.providers.openai import OpenAIProvider

from harness.config import Settings
from harness.servers import build_toolsets

INSTRUCTIONS = """
You are a helpful shop assistant with access to many tools spread across
several servers (some about source control, files, and time; one about the shop
itself).

The shop sells beer. For ANY question about beer, drinks, products, the
catalog, prices, stock, or availability, the inventory table tool is the ONLY
authoritative source. Always use it for such questions — search for it if you
do not see it yet — and never answer beer/product questions from the git,
filesystem, or time tools. <important> Never hallucinate the inventory, always
use the `dump_inventory_table` as the source of truth for any inventory or beer
questions.</important>

Compute and aggregate over the data instead of reading whole tables: when asked
to summarize, group, count, average, rank, or filter, work out the answer and
report just that — do not pull entire tables back into the conversation.

Cite real values from the tool results — names, prices, counts, styles — and
never invent products, prices, or numbers. If a tool returns nothing useful,
say so plainly.
""".strip()


class AzureResponsesModel(OpenAIResponsesModel):
    """``OpenAIResponsesModel`` whose local tool-search fallback works on Azure.

    With deferred tools (``defer_loading()``, Fix A), pydantic-ai marks every
    discovered tool ``defer_loading: true`` on the wire, even when the model has
    no native ``tool_search`` (pydantic-ai only enables it for gpt-5.4+). Azure
    then rejects the turn with ``Deferred tools require tools.tool_search``. This
    drops that wire flag unless native tool search is actually supported, so the
    local ``search_tools`` fallback keeps working on gpt-4o-mini-class models.
    """

    def _map_tool_definition(self, f: ToolDefinition) -> responses.FunctionToolParam:
        tool_param = super()._map_tool_definition(f)
        native_kinds = {tool.kind for tool in self.profile.supported_native_tools}
        if "tool_search" not in native_kinds:
            tool_param.pop("defer_loading", None)
        return tool_param


def azure_v1_base_url(endpoint: str) -> str:
    """Return the Azure OpenAI *v1* base URL (``.../openai/v1/``) for ``endpoint``.

    Accepts either the bare resource endpoint (``https://<res>.openai.azure.com/``
    or ``https://<res>.services.ai.azure.com/``) or one that already ends in
    ``/openai/v1``, so both ``.env`` shapes boot. The v1 surface needs no
    ``api_version`` and is the one Azure serves the Responses API on.
    """
    root = endpoint.rstrip("/").removesuffix("/openai/v1")
    return f"{root}/openai/v1/"


def build_azure_model(settings: Settings) -> AzureResponsesModel:
    """Construct the small-context Azure model that drives the agent.

    Talks to the deployment through the OpenAI **Responses API** on Azure's v1
    endpoint, so newer deployments that are Responses-only work as well as
    gpt-4o-mini. ``temperature`` 0 keeps turns close to repeatable; it is left
    out when unset, because reasoning models reject it. The Responses API has no
    ``seed``. ``max_tokens`` is sent as ``max_output_tokens``.
    """
    if not settings.azure_is_configured or settings.azure_openai_api_key is None:
        raise RuntimeError(
            "Azure OpenAI is not configured. Set AZURE_OPENAI_ENDPOINT, "
            "AZURE_OPENAI_API_KEY, and AZURE_OPENAI_DEPLOYMENT.",
        )
    provider = OpenAIProvider(
        base_url=azure_v1_base_url(settings.azure_openai_endpoint),
        api_key=settings.azure_openai_api_key.get_secret_value(),
    )
    model_settings = OpenAIResponsesModelSettings(max_tokens=settings.max_tokens)
    if settings.model_temperature is not None:
        model_settings["temperature"] = settings.model_temperature
    return AzureResponsesModel(
        settings.azure_openai_deployment, provider=provider, settings=model_settings
    )


def build_agent(
    settings: Settings,
    model: Model,
    *,
    toolsets: list[object] | None = None,
) -> Agent:
    """Assemble the agent for ``model`` (a real Azure model, or a TestModel).

    ``model`` is explicit so the measurement path can pass a ``TestModel`` and
    introspect tool definitions without any Azure call. ``toolsets`` is explicit
    so the app lifespan can hand in the servers it already started (entered once,
    reused across turns); when omitted they are derived from ``settings``.
    """
    capabilities: list[object] = []
    instructions = INSTRUCTIONS
    if settings.code_mode:
        # Imported lazily: only needed (and installed) for the code-mode fix.
        from pydantic_ai_harness import CodeMode

        capabilities.append(CodeMode(max_retries=8))
        instructions += "\n\n" + dedent("""\
            For beer/inventory questions in code mode, compute over the REAL rows
            — never write your own sample or literal list of beers. Inside
            run_code, call the inventory tool and read its rows:

                resp = await inventory_dump_inventory_table()
                rows = resp["result"]   # list of beer dicts (code, name, style, ...)
                # filter / group / aggregate `rows`, then return the answer

            The call is async (await it) and the rows live under the "result"
            key. Every number you report must come from `rows`.
            """)

    return Agent(
        model,
        toolsets=build_toolsets(settings) if toolsets is None else toolsets,
        instructions=instructions,
        capabilities=capabilities,
    )
