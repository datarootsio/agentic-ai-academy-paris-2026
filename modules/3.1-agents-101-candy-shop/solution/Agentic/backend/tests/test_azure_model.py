"""The Azure model is built on the Responses API via the v1 endpoint (no network)."""

from unittest import TestCase

from pydantic_ai.models.openai import OpenAIResponsesModel

from app.config import AzureOpenAISettings
from app.services.azure_model import azure_v1_base_url, build_azure_model


class AzureModelTests(TestCase):
    def test_v1_base_url_normalises_both_endpoint_shapes(self) -> None:
        for endpoint in (
            "https://res.openai.azure.com",
            "https://res.openai.azure.com/",
            "https://res.openai.azure.com/openai/v1",
            "https://res.openai.azure.com/openai/v1/",
        ):
            with self.subTest(endpoint=endpoint):
                self.assertEqual(
                    azure_v1_base_url(endpoint),
                    "https://res.openai.azure.com/openai/v1/",
                )

    def test_build_azure_model_uses_responses_api(self) -> None:
        settings = AzureOpenAISettings(
            api_key="test-key",
            endpoint="https://res.openai.azure.com/",
            deployment="gpt-4.1-mini",
        )

        model = build_azure_model(settings)

        self.assertIsInstance(model, OpenAIResponsesModel)
        self.assertEqual(model.model_name, "gpt-4.1-mini")
        self.assertEqual(
            str(model.client.base_url), "https://res.openai.azure.com/openai/v1/"
        )

    def test_build_azure_model_requires_config(self) -> None:
        with self.assertRaises(RuntimeError):
            build_azure_model(AzureOpenAISettings())
