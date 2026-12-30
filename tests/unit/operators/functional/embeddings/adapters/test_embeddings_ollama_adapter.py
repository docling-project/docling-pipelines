# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the embeddings OllamaLLMAdapter: output validation of single and batch embeddings.

OllamaClient is patched with an autospec mock, so no Ollama server is contacted.
"""

import re
from unittest.mock import patch

import pytest

from docpipe.core.operators.functional.embeddings.adapters.outbound.ollama_adapter import OllamaLLMAdapter

MODEL = "nomic-embed-text"


@pytest.fixture
def ollama_client():
    """Patch OllamaClient in the adapter module; yield the client instance the adapter will use."""
    with patch(
        "docpipe.core.operators.functional.embeddings.adapters.outbound.ollama_adapter.OllamaClient", autospec=True
    ) as client_cls:
        yield client_cls.return_value


class TestGenerateEmbeddings:
    """Single-text embeddings."""

    @pytest.mark.parametrize("bad_output", [[], {"embedding": [0.1]}], ids=["empty", "not-a-list"])
    def test_invalid_output_raises_value_error(self, ollama_client, bad_output):
        """An empty or non-list vector from the client raises ValueError naming the model."""
        ollama_client.generate_embeddings.return_value = bad_output
        adapter = OllamaLLMAdapter(model_name=MODEL, validate_model=False)

        with pytest.raises(ValueError, match=re.escape(f"Invalid embeddings from Ollama model '{MODEL}'")):
            adapter.generate_embeddings("hello")


class TestGenerateEmbeddingsBatch:
    """Batch embeddings."""

    def test_valid_vectors_are_returned_in_order(self, ollama_client):
        """Valid vectors from the client are returned unchanged and in input order."""
        ollama_client.generate_embeddings_batch.return_value = [[0.1, 0.2], [0.3, 0.4]]
        adapter = OllamaLLMAdapter(model_name=MODEL, validate_model=False)

        assert adapter.generate_embeddings_batch(["a", "b"]) == [[0.1, 0.2], [0.3, 0.4]]
        ollama_client.generate_embeddings_batch.assert_called_once_with(["a", "b"])

    @pytest.mark.parametrize("bad_output", [[], "0.3"], ids=["empty", "not-a-list"])
    def test_invalid_vector_raises_with_its_index(self, ollama_client, bad_output):
        """An empty or non-list vector at position 1 raises ValueError naming that index."""
        ollama_client.generate_embeddings_batch.return_value = [[0.1, 0.2], bad_output]
        adapter = OllamaLLMAdapter(model_name=MODEL, validate_model=False)

        with pytest.raises(ValueError, match=re.escape(f"Invalid embeddings from Ollama model '{MODEL}' at index 1")):
            adapter.generate_embeddings_batch(["a", "b"])
