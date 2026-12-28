# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for choosing which vector stores are searched and whether the table is queried."""

from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock

import pytest

from docpipe.core.assets.derivatives.domain.models.derivative import (
    ColumnMapping,
    DerivativeConflict,
    DocumentSetDerivative,
    EmbeddingSpec,
    VectorStoreDerivative,
)
from docpipe.core.retrieval.application.target_planner import TargetPlan, TargetPlanner
from docpipe.core.retrieval.domain.models.query import NoteCode
from docpipe.core.retrieval.domain.models.targets import EmbeddingModel, VectorStoreTarget
from docpipe.core.retrieval.factories.config import RetrievalConfig

_CONFIG: dict[str, Any] = {
    "vector_stores": {
        "opensearch": {"default": {"host": "main"}, "eu": {"host": "eu"}},
        "milvus": {"uri": "milvus"},
        "weaviate": {"host": "weaviate"},
        "pinecone": {"host": "pinecone"},
    },
    "llm": {"provider": "litellm", "model_id": "m"},
    "embeddings": {"default_provider": "litellm", "allowed_models": {"litellm": ["e5"], "huggingface": ["*"]}},
}
_ADAPTERS = {
    "opensearch": MagicMock(supports_acl_filter=True),
    "milvus": MagicMock(supports_acl_filter=False),
    "weaviate": MagicMock(supports_acl_filter=False),
}
_EMBEDDING = EmbeddingSpec(embedding_type="dense", provider="litellm", model_id="e5", dimension_size=384)
_STORE = VectorStoreDerivative(provider="opensearch", path="docs", embedding=_EMBEDDING)


def _plan(
    *stores: VectorStoreDerivative, protected: bool = False, sql_enabled: bool = True, **fields: Any
) -> TargetPlan:
    derivative = DocumentSetDerivative(
        **{"document_set_id": "set", "vector_stores": list(stores), "acl_protected": protected} | fields
    )
    config = RetrievalConfig.model_validate(_CONFIG | {"sql": {"enabled": sql_enabled}})
    return TargetPlanner.plan(derivative=derivative, config=config, adapters=_ADAPTERS, caller="alice")


def test_unmapped_columns_use_the_operator_defaults() -> None:
    plan = _plan(_STORE)

    assert plan.notes == []
    assert plan.targets == [
        VectorStoreTarget(
            document_set_id="set",
            provider="opensearch",
            path="docs",
            connection={"host": "main"},
            embedding=EmbeddingModel(provider="litellm", model_id="e5"),
            document_id_field="document_id",
            text_field="text",
            vector_field="vector_embeddings",
            correlatable=True,
        )
    ]


def test_mapped_columns_are_used() -> None:
    columns = ColumnMapping(document_id="doc", text="body", vector="vec_v2", sparse="words")

    [target] = _plan(replace(_STORE, column_mapping=columns, add_sparse_vector=True)).targets

    fields = (target.document_id_field, target.text_field, target.vector_field, target.sparse_field)
    assert fields == ("doc", "body", "vec_v2", "words")


@pytest.mark.parametrize(
    ("provider", "field"),
    [("milvus", "sparse_vector"), ("opensearch", "sparse_embeddings"), ("weaviate", "sparse_embeddings")],
)
def test_unmapped_sparse_field_uses_the_default_of_its_provider(provider: str, field: str) -> None:
    [target] = _plan(replace(_STORE, provider=provider, add_sparse_vector=True)).targets

    assert target.sparse_field == field


@pytest.mark.parametrize("add_sparse_vector", [None, False])
def test_sparse_field_needs_a_sparse_store(add_sparse_vector: bool | None) -> None:
    store = replace(_STORE, add_sparse_vector=add_sparse_vector, column_mapping=ColumnMapping(sparse="words"))

    [target] = _plan(store).targets

    assert target.sparse_field is None


@pytest.mark.parametrize(
    ("store", "note"),
    [
        (replace(_STORE, embedding=None), NoteCode.NO_EMBEDDING_MODEL),
        (replace(_STORE, embedding=replace(_EMBEDDING, model_id=None)), NoteCode.NO_EMBEDDING_MODEL),
        (
            replace(_STORE, embedding=replace(_EMBEDDING, embedding_type="binary")),
            NoteCode.EMBEDDING_TYPE_UNSUPPORTED,
        ),
        (replace(_STORE, embedding=replace(_EMBEDDING, model_id="other")), NoteCode.EMBEDDING_MODEL_NOT_ALLOWED),
        (replace(_STORE, embedding=replace(_EMBEDDING, provider="watsonx")), NoteCode.EMBEDDING_MODEL_NOT_ALLOWED),
        (replace(_STORE, provider="pinecone"), NoteCode.PROVIDER_UNSUPPORTED),
        (replace(_STORE, connection="us"), NoteCode.CONNECTION_NOT_CONFIGURED),
        (replace(_STORE, connection=""), NoteCode.CONNECTION_NOT_CONFIGURED),
    ],
    ids=[
        "no-embedding",
        "no-model",
        "binary",
        "model-not-listed",
        "provider-not-listed",
        "no-adapter",
        "no-connection",
        "empty-connection",
    ],
)
def test_unusable_store_is_skipped(store: VectorStoreDerivative, note: NoteCode) -> None:
    assert _plan(store) == TargetPlan(targets=[], query_table=True, notes=[note])


@pytest.mark.parametrize(
    ("spec", "model"),
    [
        (replace(_EMBEDDING, provider=None), EmbeddingModel(provider="litellm", model_id="e5")),
        (
            replace(_EMBEDDING, embedding_type=None, dimension_size=None),
            EmbeddingModel(provider="litellm", model_id="e5"),
        ),
        (
            replace(_EMBEDDING, provider="huggingface", model_id="any"),
            EmbeddingModel(provider="huggingface", model_id="any"),
        ),
    ],
    ids=["default-provider", "type-and-size-not-recorded", "wildcard"],
)
def test_embedding_model(spec: EmbeddingSpec, model: EmbeddingModel) -> None:
    [target] = _plan(replace(_STORE, embedding=spec)).targets

    assert target.embedding == model


def test_model_without_any_provider_is_not_allowed() -> None:
    derivative = DocumentSetDerivative(
        document_set_id="set", vector_stores=[replace(_STORE, embedding=replace(_EMBEDDING, provider=None))]
    )

    plan = TargetPlanner.plan(derivative=derivative, config=RetrievalConfig(), adapters=_ADAPTERS, caller="alice")

    assert plan.targets == []
    assert plan.notes == [NoteCode.EMBEDDING_MODEL_NOT_ALLOWED, NoteCode.SQL_DISABLED]


def test_named_connection_is_used() -> None:
    [target] = _plan(replace(_STORE, connection="eu")).targets

    assert target.connection == {"host": "eu"}


def test_protected_store_is_filtered_for_the_caller() -> None:
    [target] = _plan(replace(_STORE, column_mapping=ColumnMapping(allowed_users="acl")), protected=True).targets

    assert (target.allowed_users_field, target.acl_user) == ("acl", "alice")


@pytest.mark.parametrize(
    "store",
    [_STORE, replace(_STORE, provider="milvus", column_mapping=ColumnMapping(allowed_users="acl"))],
    ids=["column-unknown", "provider-cannot-filter"],
)
def test_protected_store_that_cannot_be_filtered_is_skipped(store: VectorStoreDerivative) -> None:
    plan = _plan(store, protected=True)
    assert plan == TargetPlan(targets=[], query_table=False, notes=[NoteCode.ACL_PROTECTED_STORE_SKIPPED])


def test_unprotected_store_has_no_filter() -> None:
    [target] = _plan(replace(_STORE, column_mapping=ColumnMapping(allowed_users="acl"))).targets

    assert (target.allowed_users_field, target.acl_user) == (None, None)


def test_set_without_stores() -> None:
    assert _plan() == TargetPlan(targets=[], query_table=True, notes=[NoteCode.NO_VECTOR_STORE])


def test_conflict_is_noted_and_the_store_is_still_searched() -> None:
    plan = _plan(_STORE, conflicts=[DerivativeConflict(provider="opensearch", kind="embedding_model")])

    assert len(plan.targets) == 1
    assert plan.notes == [NoteCode.EMBEDDING_CONFLICT]


def test_skipped_stores_do_not_stop_the_others_and_are_noted_once() -> None:
    unsupported = replace(_STORE, provider="pinecone")

    plan = _plan(unsupported, unsupported, _STORE)

    assert [target.path for target in plan.targets] == ["docs"]
    assert plan.notes == [NoteCode.PROVIDER_UNSUPPORTED]


def test_derivative_without_a_document_set_id_is_rejected() -> None:
    with pytest.raises(ValueError, match="no document set ID"):
        _plan(_STORE, document_set_id=None)


def test_correlatable_store_is_marked() -> None:
    plan = _plan(_STORE, replace(_STORE, correlatable=False))

    assert [target.correlatable for target in plan.targets] == [True, False]


def test_table_is_not_queried_when_sql_is_disabled() -> None:
    plan = _plan(_STORE, sql_enabled=False)

    assert not plan.query_table
    assert plan.notes == [NoteCode.SQL_DISABLED]


def test_table_of_a_protected_set_is_never_queried() -> None:
    """The store can be filtered for the caller, but the table cannot."""
    plan = _plan(replace(_STORE, column_mapping=ColumnMapping(allowed_users="acl")), protected=True)

    assert len(plan.targets) == 1
    assert not plan.query_table
    assert plan.notes == [NoteCode.ACL_PROTECTED_STORE_SKIPPED]


def test_unknown_acl_state_counts_as_protected() -> None:
    """A set without a card gets no explicit ``acl_protected``, so the default decides."""
    derivative = DocumentSetDerivative(document_set_id="set")
    config = RetrievalConfig.model_validate(_CONFIG | {"sql": {"enabled": True}})

    plan = TargetPlanner.plan(derivative=derivative, config=config, adapters=_ADAPTERS, caller="alice")

    assert not plan.query_table
    assert NoteCode.ACL_PROTECTED_STORE_SKIPPED in plan.notes
