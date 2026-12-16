# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the embeddings HuggingFaceLLMAdapter registered in the embeddings adapter factory.

HuggingFaceLLMClient is patched with an autospec mock, so no model is loaded.
"""

from unittest.mock import patch

import pytest

from docpipe.core.operators.functional.embeddings.adapters.outbound.factories.llm_adapter_factory import (
    LLMAdapterFactory,
)
from docpipe.core.operators.functional.embeddings.adapters.outbound.huggingface_adapter import HuggingFaceLLMAdapter


@pytest.mark.xfail(
    strict=True,
    reason="#823: HuggingFaceLLMAdapter lacks get_config_schema, so the registered adapter cannot be instantiated",
)
def test_registered_huggingface_adapter_can_be_created():
    """The factory builds the registered "huggingface" adapter, which delegates embeddings to its client."""
    with patch(
        "docpipe.core.operators.functional.embeddings.adapters.outbound.huggingface_adapter.HuggingFaceLLMClient",
        autospec=True,
    ) as client_cls:
        client_cls.return_value.generate_embeddings.return_value = [0.1, 0.2]
        adapter = LLMAdapterFactory.create("huggingface", "sentence-transformers/all-MiniLM-L6-v2", use_local=True)

    assert isinstance(adapter, HuggingFaceLLMAdapter)
    assert adapter.generate_embeddings("hello") == [0.1, 0.2]
