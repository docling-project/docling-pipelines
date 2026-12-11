# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Edge-case unit tests for LiteLLMLLMClient: API key lookup per provider and streamed chunk handling.

``litellm.completion`` is patched, so no provider is called.
"""

import os
from types import SimpleNamespace
from unittest.mock import patch

import litellm
import pytest

from docpipe.integrations.litellm.client import PROVIDER_ENV_VARS, LiteLLMLLMClient


@pytest.fixture(autouse=True)
def _clean_provider_environment(monkeypatch):
    """Unset every provider key variable, then restore the environment and ``litellm.api_base`` after the test.

    The client exports keys into ``os.environ`` itself, so the whole mapping is restored, not only
    the variables the test sets.
    """
    monkeypatch.setattr(litellm, "api_base", None)
    with patch.dict(os.environ):
        for env_var in PROVIDER_ENV_VARS.values():
            os.environ.pop(env_var, None)
        yield


class TestApiKeyResolution:
    """Which key a client picks up when none is passed explicitly."""

    def test_prefixed_model_reads_its_provider_variable_only(self, monkeypatch):
        """An ``ollama/`` model reads OLLAMA_API_KEY and exports the key to no other provider's variable."""
        monkeypatch.setenv("OLLAMA_API_KEY", "ollama-test-key")  # pragma: allowlist secret

        client = LiteLLMLLMClient(model_name="ollama/llama3")

        assert client.api_key == "ollama-test-key"  # pragma: allowlist secret
        exported = {name for name in PROVIDER_ENV_VARS.values() if name in os.environ}
        assert exported == {"OLLAMA_API_KEY"}

    def test_empty_provider_variable_is_accepted_without_export(self, monkeypatch):
        """An empty OPENAI_API_KEY (keyless local endpoint) is accepted and left empty."""
        monkeypatch.setenv("OPENAI_API_KEY", "")

        client = LiteLLMLLMClient(model_name="gpt-4", api_base="http://llm-proxy.test:4000")

        assert client.api_key == ""
        assert os.environ["OPENAI_API_KEY"] == ""


class TestStreamedChat:
    """``chat(stream=True)`` assembling text from streamed chunks."""

    def test_chunks_without_text_are_skipped(self):
        """Chunks with no ``choices`` attribute, no choices, or an empty delta contribute nothing."""
        chunks = [
            SimpleNamespace(),
            SimpleNamespace(choices=[]),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None))]),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(role="assistant"))]),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="hello"))]),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=" world"))]),
        ]
        client = LiteLLMLLMClient(model_name="gpt-4", api_key="sk-test")  # pragma: allowlist secret

        with patch.object(litellm, "completion", return_value=iter(chunks)):
            reply = client.chat([{"role": "user", "content": "hi"}], stream=True)

        assert reply == "hello world"
