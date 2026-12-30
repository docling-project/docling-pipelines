# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for LLMAdapterFactory with a provider that is declared supported but has no adapter.

A provider added to one of the supported-provider sets without a matching branch must fail with a
clear "not yet implemented" error instead of returning None. Each test extends the relevant set for
its own duration only.
"""

import re

import pytest

from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory

FUTURE_PROVIDER = "future-llm"


@pytest.mark.parametrize(
    ("providers_attribute", "create", "capability"),
    [
        ("INFERENCE_PROVIDERS", LLMAdapterFactory.create_inference_adapter, "inference"),
        ("EMBEDDING_PROVIDERS", LLMAdapterFactory.create_embedding_adapter, "embeddings"),
        ("TEXT_DETECTION_PROVIDERS", LLMAdapterFactory.create_text_detection_adapter, "text detection"),
    ],
    ids=["inference", "embedding", "text-detection"],
)
def test_supported_but_unimplemented_provider_raises(monkeypatch, providers_attribute, create, capability):
    """A provider listed as supported for a capability but not wired to an adapter raises ValueError."""
    supported = getattr(LLMAdapterFactory, providers_attribute)
    monkeypatch.setattr(LLMAdapterFactory, providers_attribute, supported | {FUTURE_PROVIDER})

    with pytest.raises(
        ValueError, match=re.escape(f"Provider '{FUTURE_PROVIDER}' not yet implemented for {capability}")
    ):
        create(provider=FUTURE_PROVIDER, model_id="some/model", provider_config={"api_key": "k"})
