# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for WatsonXAdapter calls made without any model name.

When neither the adapter nor the call names a model, the adapter must leave the model already
configured on the underlying client untouched. The WatsonX clients are patched with autospec mocks.
"""

from unittest.mock import patch

import pytest

from docpipe.core.adapters import WatsonXAdapter

PRESET_MODEL = "preset/model-on-client"


@pytest.fixture
def adapter_without_model():
    """Yield an adapter built without a model name, plus its patched inference and embedding clients."""
    with (
        patch("docpipe.core.adapters.watsonx.watsonx_adapter.WatsonXClient", autospec=True) as inference_cls,
        patch(
            "docpipe.core.adapters.watsonx.watsonx_adapter.WatsonxRestEmbeddingClient", autospec=True
        ) as embedding_cls,
    ):
        inference = inference_cls.return_value
        inference.model_name = PRESET_MODEL
        embedding = embedding_cls.return_value
        embedding.model_name = PRESET_MODEL
        adapter = WatsonXAdapter(
            api_key="wx-test-key",  # pragma: allowlist secret
            api_base="https://wx.test",
            container_id="project-1",
            container_kind="project",
        )
        yield adapter, inference, embedding


class TestNoModelName:
    """Calls where neither the adapter nor the call supplies a model name."""

    def test_chat_keeps_client_model(self, adapter_without_model):
        """``chat`` forwards the messages and leaves the client's model unchanged."""
        adapter, inference, _embedding = adapter_without_model
        inference.chat.return_value = "hi"
        messages = [{"role": "user", "content": "hello"}]

        assert adapter.chat(messages=messages) == "hi"
        assert inference.model_name == PRESET_MODEL
        inference.chat.assert_called_once_with(messages=messages)

    def test_generate_keeps_client_model(self, adapter_without_model):
        """``generate`` forwards the prompt and leaves the client's model unchanged."""
        adapter, inference, _embedding = adapter_without_model
        inference.generate.return_value = "text"

        assert adapter.generate(prompt="write") == "text"
        assert inference.model_name == PRESET_MODEL
        inference.generate.assert_called_once_with(prompt="write")

    def test_generate_embeddings_keeps_client_model(self, adapter_without_model):
        """``generate_embeddings`` returns the client's vector and leaves its model unchanged."""
        adapter, _inference, embedding = adapter_without_model
        embedding.generate_embeddings.return_value = [0.1, 0.2]

        assert adapter.generate_embeddings(text="hello") == [0.1, 0.2]
        assert embedding.model_name == PRESET_MODEL

    def test_generate_embeddings_batch_keeps_client_model(self, adapter_without_model):
        """``generate_embeddings_batch`` returns the client's vectors and leaves its model unchanged."""
        adapter, _inference, embedding = adapter_without_model
        embedding.generate_embeddings_batch.return_value = [[0.1], [0.2]]

        assert adapter.generate_embeddings_batch(texts=["a", "b"]) == [[0.1], [0.2]]
        assert embedding.model_name == PRESET_MODEL
