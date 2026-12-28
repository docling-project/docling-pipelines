# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the retrieval domain models."""

from typing import Any

import pytest

from docpipe.core.retrieval.domain.models.query import Hit, QueryRequest
from docpipe.core.retrieval.domain.models.targets import EmbeddingModel, VectorStoreTarget


@pytest.mark.parametrize(
    "fields",
    [
        {"query": "q", "document_library_id": "lib"},
        {"query": "q" * 2048, "document_set_id": "set", "limit": 1},
        {"query": "q", "document_set_id": "set", "limit": 100},
    ],
)
def test_valid_request(fields: dict[str, Any]) -> None:
    QueryRequest(**fields)


@pytest.mark.parametrize(
    "fields",
    [
        {"query": " ", "document_set_id": "set"},
        {"query": "q" * 2049, "document_set_id": "set"},
        {"query": "q"},
        {"query": "q", "document_set_id": "set", "document_library_id": "lib"},
        {"query": "q", "document_set_id": "set", "limit": 0},
        {"query": "q", "document_set_id": "set", "limit": 101},
    ],
    ids=["blank", "too-long", "no-target", "two-targets", "limit-low", "limit-high"],
)
def test_invalid_request(fields: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        QueryRequest(**fields)


def _target(**overrides: Any) -> VectorStoreTarget:
    fields: dict[str, Any] = {
        "document_set_id": "set",
        "provider": "opensearch",
        "path": "docs",
        "connection": {"password": "hunter2"},  # pragma: allowlist secret
        "embedding": EmbeddingModel(provider="litellm", model_id="m"),
        "document_id_field": "document_id",
        "document_name_field": "document_name",
        "text_field": "text",
        "vector_field": "vector_embeddings",
    }
    return VectorStoreTarget(**(fields | overrides))


def test_target_repr_holds_no_credentials() -> None:
    assert "hunter2" not in repr(_target())


@pytest.mark.parametrize("half_filter", [{"acl_user": "alice"}, {"allowed_users_field": "allowed_users"}])
def test_target_with_half_an_acl_filter_is_rejected(half_filter: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="set together"):
        _target(**half_filter)


@pytest.mark.parametrize(
    "fields",
    [
        {"document_id": "d", "text": ["secret"]},
        {"document_id": 7, "text": "secret"},
        {"document_id": "d", "document_name": ["secret"], "text": "t"},
    ],
)
def test_hit_rejects_other_types_without_repeating_the_value(fields: dict[str, Any]) -> None:
    with pytest.raises(TypeError) as error:
        Hit(**fields, score=1)
    assert "secret" not in str(error.value)
