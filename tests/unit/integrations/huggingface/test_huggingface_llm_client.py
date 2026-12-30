# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for HuggingFaceLLMClient failure handling and configuration validation.

SentenceTransformer and InferenceClient are patched, and the retry backoff sleep is disabled,
so no model is downloaded and no request leaves the process.
"""

from unittest.mock import MagicMock, patch

import pytest

from docpipe.exceptions.docpipe_exceptions import ConfigurationError, ExternalServiceError
from docpipe.integrations.huggingface.client import HuggingFaceLLMClient

MODEL = "sentence-transformers/all-MiniLM-L6-v2"


@pytest.fixture(autouse=True)
def _isolated_model_cache(monkeypatch):
    """Give every test an empty class-level model cache and skip the retry backoff sleeps."""
    monkeypatch.setattr(HuggingFaceLLMClient, "_loaded_models", {})
    monkeypatch.setattr("docpipe.integrations.base_llm_client.time.sleep", lambda _seconds: None)


def _local_client() -> HuggingFaceLLMClient:
    """Build a local-mode client backed by a stand-in SentenceTransformer."""
    with patch("sentence_transformers.SentenceTransformer", return_value=MagicMock(spec_set=["encode"])):
        return HuggingFaceLLMClient(model_name=MODEL, use_local=True)


def _api_client() -> HuggingFaceLLMClient:
    """Build an API-mode client backed by a stand-in InferenceClient."""
    token = "hf-test-token"  # pragma: allowlist secret
    with patch("huggingface_hub.InferenceClient", return_value=MagicMock(spec_set=["feature_extraction"])):
        return HuggingFaceLLMClient(model_name=MODEL, use_local=False, api_token=token)


class TestUninitializedBackend:
    """Embedding calls after the backing model or API client has been dropped."""

    def test_local_batch_without_model_raises_external_service_error(self):
        """A local batch with no loaded model fails as ExternalServiceError caused by ConfigurationError."""
        client = _local_client()
        client.model = None

        with pytest.raises(ExternalServiceError, match="Failed to generate batch embeddings") as exc_info:
            client.generate_embeddings_batch(["one", "two"])

        assert isinstance(exc_info.value.__cause__, ConfigurationError)
        assert "Local model not initialized" in str(exc_info.value)

    @pytest.mark.parametrize(
        ("call", "expected_prefix"),
        [
            (lambda client: client.generate_embeddings("one"), "Failed to generate embeddings"),
            (lambda client: client.generate_embeddings_batch(["one", "two"]), "Failed to generate batch embeddings"),
        ],
        ids=["single", "batch"],
    )
    def test_api_call_without_client_raises_external_service_error(self, call, expected_prefix):
        """An API-mode call with no InferenceClient fails as ExternalServiceError caused by ConfigurationError."""
        client = _api_client()
        client.client = None

        with pytest.raises(ExternalServiceError, match=expected_prefix) as exc_info:
            call(client)

        assert isinstance(exc_info.value.__cause__, ConfigurationError)
        assert "API client not initialized" in str(exc_info.value)


class TestValidateConfiguration:
    """``validate_configuration`` on constructed clients."""

    def test_local_client_without_token_is_valid(self):
        """Local inference needs no API token, so validation passes."""
        client = _local_client()
        client.api_token = None

        client.validate_configuration()

    def test_api_client_with_token_is_valid(self):
        """API inference with a token passes validation."""
        _api_client().validate_configuration()

    def test_api_client_without_token_is_rejected(self):
        """API inference whose token was removed fails validation with the token hint."""
        client = _api_client()
        client.api_token = None

        with pytest.raises(ConfigurationError, match="HuggingFace API token required for remote inference"):
            client.validate_configuration()
