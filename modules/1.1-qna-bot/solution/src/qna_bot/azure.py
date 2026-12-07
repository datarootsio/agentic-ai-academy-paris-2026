"""The cloud edge: the only module that talks to Azure OpenAI (AI Foundry).

This is a deliberately small, dependency-free adapter. It takes its connection
parameters as arguments and imports nothing from the rest of the app, so the
API layer never sees a cloud SDK. That keeps the project portable — swap this
module for a Bedrock equivalent and nothing else changes — and makes the
boundary trivial to mock in tests.

The chat model is driven through a Pydantic AI ``Agent`` over the OpenAI
**Responses API** on Azure's v1 endpoint (``<endpoint>/openai/v1/``, no
``api_version``), which also serves Responses-only deployments; the rest of the
app only sees the plain-``str`` answer. Authentication is key-based: the Azure
OpenAI API key is passed in (a Container Apps secret in Azure, ``.env`` locally).
No managed identity is used for model access here; the deployment's managed
identity exists only to pull the image from ACR.
"""

from functools import lru_cache

from pydantic_ai import Agent
from pydantic_ai.models.openai import (
    OpenAIResponsesModel,
    OpenAIResponsesModelSettings,
)
from pydantic_ai.providers.openai import OpenAIProvider


@lru_cache
def _model(endpoint: str, api_key: str, deployment: str) -> OpenAIResponsesModel:
    """Return an Azure OpenAI Responses-API model for ``deployment``, keyed by config.

    Targets the Azure OpenAI v1 GA API (``<endpoint>/openai/v1/``), which needs
    no ``api-version`` and serves the newest models as they ship. Cached so a
    single underlying httpx client is reused per configuration.
    """
    # Accept the resource endpoint or a v1 URL copied from the portal.
    resource = endpoint.rstrip("/").removesuffix("/openai/v1")
    return OpenAIResponsesModel(
        deployment,
        provider=OpenAIProvider(base_url=f"{resource}/openai/v1/", api_key=api_key),
    )


async def get_answer(
    endpoint: str,
    deployment: str,
    api_key: str,
    system_prompt: str,
    query: str,
    temperature: float | None = 0.0,
) -> str:
    """Send the prompt to the Azure OpenAI chat model and return its answer.

    Args:
        endpoint: Azure OpenAI resource endpoint (bare or ending in ``/openai/v1``).
        deployment: Name of the deployed chat model.
        api_key: Azure OpenAI API key used to authenticate.
        system_prompt: The fully formatted system instruction (KB folded in).
        query: The user's question.
        temperature: Sampling temperature; ``None`` leaves it out of the request,
            for a deployment that rejects it even with reasoning off.

    Returns:
        The model's answer, stripped of surrounding whitespace.
    """
    # Reasoning off: the answer is a lookup in the prompt, not a puzzle, and
    # Luna-tier models only accept ``temperature`` when reasoning is off.
    # Not stored: the Responses API keeps requests by default, and every request
    # carries the whole KB plus the user's question.
    model_settings = OpenAIResponsesModelSettings(
        openai_reasoning_effort="none", openai_store=False
    )
    if temperature is not None:
        model_settings["temperature"] = temperature
    agent = Agent(
        _model(endpoint, api_key, deployment),
        system_prompt=system_prompt,
        model_settings=model_settings,
    )
    result = await agent.run(query)
    return result.output.strip()
