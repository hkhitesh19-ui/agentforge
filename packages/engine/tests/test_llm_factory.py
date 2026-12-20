import pytest

from agentforge_engine.llm.anthropic import AnthropicAdapter
from agentforge_engine.llm.factory import ProviderNotConfigured, create_adapter
from agentforge_engine.llm.mock import MockLlm
from agentforge_engine.llm.openai import OpenAiAdapter


def test_mock_provider_needs_no_configuration() -> None:
    adapter = create_adapter("mock")

    assert isinstance(adapter, MockLlm)
    assert adapter.provider == "mock"


def test_openai_requires_an_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(ProviderNotConfigured) as error:
        create_adapter("openai", model="gpt-test")

    assert error.value.code == "PROVIDER_NOT_CONFIGURED"
    assert "OPENAI_API_KEY" in str(error.value)


def test_openai_requires_a_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")

    with pytest.raises(ProviderNotConfigured):
        create_adapter("openai")


def test_openai_adapter_builds_with_key_and_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")

    adapter = create_adapter("openai", model="gpt-test")

    assert isinstance(adapter, OpenAiAdapter)
    assert adapter.model == "gpt-test"


def test_anthropic_adapter_builds_with_key_and_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")

    adapter = create_adapter("anthropic", model="claude-test")

    assert isinstance(adapter, AnthropicAdapter)


def test_unknown_provider_is_rejected() -> None:
    with pytest.raises(ProviderNotConfigured):
        create_adapter("mystery")
