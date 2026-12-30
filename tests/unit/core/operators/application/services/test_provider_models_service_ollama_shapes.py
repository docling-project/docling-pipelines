# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for ProviderModelsService Ollama listing with unusual server responses.

``ollama.Client`` is patched with a stand-in limited to the calls the service makes.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from docpipe.core.operators.application.services.provider_models_service import ProviderModelsService


def _fake_server() -> MagicMock:
    """Return a stand-in for an ``ollama.Client`` instance with only list, show and embed."""
    return MagicMock(spec_set=["list", "show", "embed"])


@pytest.mark.parametrize(
    "listing",
    [{"data": [{"name": "granite4:latest"}]}, "granite4:latest"],
    ids=["dict-without-models-key", "unexpected-type"],
)
def test_unrecognised_listing_shape_yields_no_models(listing):
    """A list() response with neither a ``models`` attribute nor a ``models`` key lists no models."""
    server = _fake_server()
    server.list.return_value = listing

    with patch("ollama.Client", return_value=server):
        models = ProviderModelsService().list_models(provider="ollama")

    assert models == []
    server.show.assert_not_called()


def test_embedding_model_with_empty_probe_has_unknown_dimension():
    """An embedding model whose probe returns no vectors is listed with ``embedding_dimension`` None."""
    server = _fake_server()
    server.list.return_value = SimpleNamespace(models=[SimpleNamespace(model="nomic-embed-text:latest")])
    server.show.return_value = SimpleNamespace(capabilities=["embedding"])
    server.embed.return_value = SimpleNamespace(embeddings=[])

    with patch("ollama.Client", return_value=server):
        models = ProviderModelsService().list_models(provider="ollama")

    assert [(model.model_id, model.functions, model.embedding_dimension) for model in models] == [
        ("nomic-embed-text:latest", ["embedding"], None)
    ]
