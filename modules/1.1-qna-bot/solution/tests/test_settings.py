"""Tests for the runtime settings that need more than a plain type."""

import pytest

from qna_bot.main import Settings


@pytest.mark.parametrize(("raw", "expected"), [("", None), ("  ", None), ("0.2", 0.2)])
def test_blank_temperature_is_unset(
    monkeypatch: pytest.MonkeyPatch, raw: str, expected: float | None
) -> None:
    """A blank ``AZURE_OPENAI_TEMPERATURE`` means "don't send temperature"."""
    monkeypatch.setenv("AZURE_OPENAI_TEMPERATURE", raw)

    assert Settings(_env_file=None).azure_openai_temperature == expected


def test_temperature_defaults_to_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AZURE_OPENAI_TEMPERATURE", raising=False)

    assert Settings(_env_file=None).azure_openai_temperature == 0.0
