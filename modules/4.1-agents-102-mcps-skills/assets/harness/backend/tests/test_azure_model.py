"""The Azure model is built on the Responses API via the v1 endpoint (no network)."""

import pytest
from pydantic_ai import ToolDefinition
from pydantic_ai.models.openai import OpenAIResponsesModel

from harness.agent import azure_v1_base_url, build_azure_model
from harness.budget import parse_overflow
from harness.config import Settings


def _settings(**overrides: object) -> Settings:
    """Build Azure-configured settings (by env-var alias), ignoring any ``.env``."""
    values: dict[str, object] = {
        "AZURE_OPENAI_ENDPOINT": "https://res.openai.azure.com/",
        "AZURE_OPENAI_API_KEY": "test-key",
        "AZURE_OPENAI_DEPLOYMENT": "gpt-4o-mini",
    }
    return Settings(_env_file=None, **(values | overrides))


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://res.openai.azure.com",
        "https://res.openai.azure.com/",
        "https://res.openai.azure.com/openai/v1",
        "https://res.openai.azure.com/openai/v1/",
    ],
)
def test_v1_base_url_normalises_both_endpoint_shapes(endpoint: str) -> None:
    """Both the bare resource URL and the ``/openai/v1`` form map to v1."""
    assert azure_v1_base_url(endpoint) == "https://res.openai.azure.com/openai/v1/"


def test_build_azure_model_uses_responses_api() -> None:
    """The builder returns a Responses model pointed at the v1 base URL."""
    model = build_azure_model(
        _settings(
            AZURE_OPENAI_ENDPOINT="https://res.services.ai.azure.com/",
            AZURE_OPENAI_DEPLOYMENT="gpt-6-luna",
        )
    )
    assert isinstance(model, OpenAIResponsesModel)
    assert model.model_name == "gpt-6-luna"
    assert str(model.client.base_url) == "https://res.services.ai.azure.com/openai/v1/"


def test_temperature_is_sent_by_default() -> None:
    """Temperature 0 is the default, for close-to-repeatable turns."""
    assert build_azure_model(_settings()).settings["temperature"] == 0.0


def test_blank_temperature_is_omitted_for_reasoning_models() -> None:
    """A blank ``HARNESS_TEMPERATURE`` means no temperature is sent at all."""
    model = build_azure_model(_settings(HARNESS_TEMPERATURE=""))
    assert "temperature" not in model.settings


def test_discovered_tools_do_not_carry_wire_defer_loading() -> None:
    """Local tool search must not send ``defer_loading`` without native support.

    Azure rejects ``defer_loading`` on a function tool unless the request also
    carries the native ``tool_search`` tool, which gpt-4o-mini does not get.
    """
    model = build_azure_model(_settings())
    discovered = ToolDefinition(
        name="inventory_dump_inventory_table",
        with_native="tool_search",
        defer_loading=False,
    )
    assert "defer_loading" not in model._map_tool_definition(discovered)


def test_responses_overflow_body_states_no_token_counts() -> None:
    """The Responses API overflow body parses to unknown used/limit tokens."""
    body = {
        "message": "Your input exceeds the context window of this model. "
        "Please adjust your input and try again.",
        "type": "invalid_request_error",
        "param": "input",
        "code": "context_length_exceeded",
    }
    report = parse_overflow(body)
    assert report.used_tokens is None
    assert report.limit_tokens is None
