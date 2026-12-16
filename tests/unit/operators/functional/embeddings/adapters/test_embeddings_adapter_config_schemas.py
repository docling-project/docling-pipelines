# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the provider config schemas the embeddings adapters expose."""

import pytest

from docpipe.core.operators.functional.embeddings.adapters.outbound.ollama_adapter import OllamaLLMAdapter
from docpipe.core.operators.functional.embeddings.adapters.outbound.watsonx_adapter import WatsonxLLMAdapter
from docpipe.core.operators.shared.llm_provider_config import LLMProviderConfig, WatsonxProviderConfig


@pytest.mark.parametrize(
    ("adapter_class", "expected_schema"),
    [(OllamaLLMAdapter, LLMProviderConfig), (WatsonxLLMAdapter, WatsonxProviderConfig)],
    ids=["ollama", "watsonx"],
)
def test_adapter_exposes_its_provider_config_schema(adapter_class, expected_schema):
    """Each adapter returns its provider config model class without being instantiated."""
    assert adapter_class.get_config_schema() is expected_schema
