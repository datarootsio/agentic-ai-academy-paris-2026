"""Unit tests for the cloud-edge adapter, with the model mocked.

No Azure credentials and no network: the LLM is driven by a Pydantic AI
``FunctionModel`` injected in place of the real Azure model. The adapter's
lru-cache is cleared per test so a mocked model never leaks into the next one.
"""

import asyncio

import pytest
from pydantic_ai import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.openai import OpenAIResponsesModel

from qna_bot import azure
from qna_bot.azure import get_answer


@pytest.fixture(autouse=True)
def _clear_caches() -> None:
    azure._model.cache_clear()


def test_get_answer_forwards_prompt_and_query_and_strips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prompt + query reach the model, reasoning off, temperature 0, stripped."""
    captured: dict[str, object] = {}

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        captured["contents"] = [
            part.content
            for message in messages
            for part in message.parts
            if isinstance(getattr(part, "content", None), str)
        ]
        settings = info.model_settings or {}
        captured["temperature"] = settings.get("temperature")
        captured["reasoning_effort"] = settings.get("openai_reasoning_effort")
        captured["store"] = settings.get("openai_store")
        return ModelResponse(parts=[TextPart(content="  Founded in 2015.  ")])

    monkeypatch.setattr(azure, "_model", lambda *a, **k: FunctionModel(respond))

    result = asyncio.run(
        get_answer(
            endpoint="https://foundry.openai.azure.com",
            deployment="gpt-test",
            api_key="secret-key",
            system_prompt="SYSTEM PROMPT WITH SOURCE",
            query="When was Dataroots founded?",
        )
    )

    assert result == "Founded in 2015."  # surrounding whitespace stripped
    assert "SYSTEM PROMPT WITH SOURCE" in captured["contents"]
    assert "When was Dataroots founded?" in captured["contents"]
    assert captured["temperature"] == 0
    # Luna-tier models reject temperature unless reasoning is switched off.
    assert captured["reasoning_effort"] == "none"
    # The Responses API stores requests by default; the KB and queries must not be.
    assert captured["store"] is False


def test_get_answer_omits_temperature_when_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``temperature=None`` is not sent at all; reasoning stays off."""
    captured: dict[str, object] = {}

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        captured["settings"] = dict(info.model_settings or {})
        return ModelResponse(parts=[TextPart(content="ok")])

    monkeypatch.setattr(azure, "_model", lambda *a, **k: FunctionModel(respond))

    asyncio.run(
        get_answer(
            endpoint="https://foundry.openai.azure.com",
            deployment="gpt-6-luna",
            api_key="secret-key",
            system_prompt="SYSTEM",
            query="Hi",
            temperature=None,
        )
    )

    assert "temperature" not in captured["settings"]
    assert captured["settings"]["openai_reasoning_effort"] == "none"
    assert captured["settings"]["openai_store"] is False


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://res.cognitiveservices.azure.com",
        "https://res.cognitiveservices.azure.com/",
        "https://res.cognitiveservices.azure.com/openai/v1/",
    ],
)
def test_model_targets_the_v1_api_without_api_version(endpoint: str) -> None:
    model = azure._model(endpoint, "secret-key", "gpt-test")

    assert model.model_name == "gpt-test"
    assert model.client.base_url == "https://res.cognitiveservices.azure.com/openai/v1/"


def test_model_uses_the_responses_api() -> None:
    model = azure._model("https://res.cognitiveservices.azure.com/", "k", "gpt-6-luna")

    assert isinstance(model, OpenAIResponsesModel)
