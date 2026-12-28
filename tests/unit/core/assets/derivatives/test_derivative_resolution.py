# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DerivativeResolution."""

import json
from pathlib import Path

import pytest

from docpipe.core.assets.derivatives.application.services.derivative_resolution import DerivativeResolution
from docpipe.core.assets.derivatives.domain.models.derivative import (
    AclState,
    ColumnMapping,
    DerivativeConflict,
    EmbeddingSpec,
    VectorStoreDerivative,
)
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardDerivativeStore,
    DataCardEmbedding,
    DataCardFeatureMapping,
    DataCardFlow,
    DataCardFlowDetails,
    DataCardJob,
    DataCardOperator,
    DataCardRun,
)

_ENTERPRISE_FIXTURE = Path(__file__).resolve().parents[1] / "document_sets" / "fixtures" / "enterprise_data_card.json"


def _embedding(
    *, feature: str = "embeddings", model_id: str | None = "model-a", dimension_size: int | None = 768
) -> DataCardOperator:
    embedding = DataCardEmbedding(
        type="dense", provider="watsonx", model_id=model_id, feature=feature, dimension_size=dimension_size
    )
    return DataCardOperator(type="embeddings", embeddings=[embedding])


def _vectordb(
    *,
    provider: str | None = "opensearch",
    path: str | None = "docs",
    connection: str | None = None,
    mappings: dict[str, str] | None = None,
) -> DataCardOperator:
    feature_mappings = None
    if mappings is not None:
        feature_mappings = [
            DataCardFeatureMapping(feature_name=feature, mapped_column_name=column)
            for feature, column in mappings.items()
        ]
    store = DataCardDerivativeStore(name=provider, path=path, connection=connection, feature_mappings=feature_mappings)
    return DataCardOperator(type="vectordb", derivative_store=store)


def _run(*operators: DataCardOperator, day: int = 1) -> DataCardRun:
    return DataCardRun(id=f"run-{day}", executed_at=f"2026-01-{day:02d}T00:00:00Z", operators=list(operators))


def _flow(*jobs: list[DataCardRun]) -> DataCardFlow:
    return DataCardFlow(
        type="docpipe_flow",
        details=DataCardFlowDetails(
            id="flow", jobs=[DataCardJob(id=f"job-{index}", runs=runs) for index, runs in enumerate(jobs)]
        ),
    )


def _single_store(*operators: DataCardOperator) -> VectorStoreDerivative:
    result = DerivativeResolution.resolve(card=DataCard(flows=[_flow([_run(*operators)])]))
    assert len(result.vector_stores) == 1
    return result.vector_stores[0]


class TestRunSelection:
    def test_only_the_latest_run_of_a_flow_counts(self) -> None:
        card = DataCard(flows=[_flow([_run(_vectordb(path="old"), day=1), _run(_vectordb(path="new"), day=2)])])

        assert [store.path for store in DerivativeResolution.resolve(card=card).vector_stores] == ["new"]

    def test_latest_run_is_found_across_jobs(self) -> None:
        card = DataCard(flows=[_flow([_run(_vectordb(path="new"), day=3)], [_run(_vectordb(path="old"), day=1)])])

        assert [store.path for store in DerivativeResolution.resolve(card=card).vector_stores] == ["new"]

    @pytest.mark.parametrize("executed_at", ["not-a-timestamp", None])
    def test_unusable_timestamp_sorts_as_oldest(self, executed_at: str | None) -> None:
        unusable = DataCardRun(id="bad", executed_at=executed_at, operators=[_vectordb(path="old")])
        card = DataCard(flows=[_flow([unusable, _run(_vectordb(path="new"))])])

        assert [store.path for store in DerivativeResolution.resolve(card=card).vector_stores] == ["new"]

    def test_timestamp_without_timezone_is_read_as_utc(self) -> None:
        naive = DataCardRun(id="naive", executed_at="2026-01-05T00:00:00", operators=[_vectordb(path="new")])
        card = DataCard(flows=[_flow([naive, _run(_vectordb(path="old"), day=1)])])

        assert [store.path for store in DerivativeResolution.resolve(card=card).vector_stores] == ["new"]

    def test_flow_without_runs_contributes_nothing(self) -> None:
        assert DerivativeResolution.resolve(card=DataCard(flows=[_flow([])])).vector_stores == []


class TestStores:
    def test_stores_of_all_flows_are_returned_newest_first(self) -> None:
        card = DataCard(flows=[_flow([_run(_vectordb(path="a"), day=1)]), _flow([_run(_vectordb(path="b"), day=2)])])

        assert [store.path for store in DerivativeResolution.resolve(card=card).vector_stores] == ["b", "a"]

    def test_same_index_on_two_connections_is_two_stores(self) -> None:
        card = DataCard(
            flows=[
                _flow([_run(_embedding(model_id="a"), _vectordb(connection="opensearch-a"), day=1)]),
                _flow([_run(_embedding(model_id="b"), _vectordb(connection="opensearch-b"), day=2)]),
                _flow([_run(_embedding(model_id="c"), _vectordb(), day=3)]),
            ]
        )

        result = DerivativeResolution.resolve(card=card)

        assert [store.connection for store in result.vector_stores] == [None, "opensearch-b", "opensearch-a"]
        assert result.conflicts == []

    def test_entries_without_a_usable_vector_store_are_skipped(self) -> None:
        store = _single_store(
            DataCardOperator(type="other_sink", derivative_store=DataCardDerivativeStore(name="other", path="x")),
            DataCardOperator(type="vectordb"),
            _vectordb(path=None),
            _vectordb(provider=None),
            _vectordb(path="valid"),
        )

        assert store.path == "valid"


class TestConflicts:
    @pytest.mark.parametrize(
        ("oldest_to_newest", "expected_kinds"),
        [
            ([("a", 768), ("a", 768)], []),
            ([("a", 768), ("b", 768)], ["embedding_model"]),
            ([("a", 384), ("a", 768)], ["embedding_dimension"]),
            ([("a", 384), ("b", 768)], ["embedding_model", "embedding_dimension"]),
            ([("a", 768), ("a", None)], []),
            ([("a", 768), (None, 768)], []),
            ([("a", 768), ("a", 1024), ("a", None)], ["embedding_dimension"]),
        ],
    )
    def test_only_known_values_that_differ_conflict(
        self, oldest_to_newest: list[tuple[str | None, int | None]], expected_kinds: list[str]
    ) -> None:
        flows = [
            _flow([_run(_embedding(model_id=model, dimension_size=dimension), _vectordb(), day=day)])
            for day, (model, dimension) in enumerate(oldest_to_newest, start=1)
        ]

        result = DerivativeResolution.resolve(card=DataCard(flows=flows))

        assert result.conflicts == [DerivativeConflict(provider="opensearch", kind=kind) for kind in expected_kinds]
        embedding = result.vector_stores[0].embedding
        assert len(result.vector_stores) == 1
        assert embedding is not None
        assert (embedding.model_id, embedding.dimension_size) == oldest_to_newest[-1]

    def test_two_models_of_one_flow_conflict(self) -> None:
        run = _run(_embedding(model_id="a"), _vectordb(), _embedding(model_id="b"), _vectordb(), day=1)

        result = DerivativeResolution.resolve(card=DataCard(flows=[_flow([run])]))

        assert result.conflicts == [DerivativeConflict(provider="opensearch", kind="embedding_model")]

    def test_store_without_an_embedding_does_not_conflict(self) -> None:
        card = DataCard(flows=[_flow([_run(_embedding(), _vectordb(), day=1)]), _flow([_run(_vectordb(), day=2)])])

        result = DerivativeResolution.resolve(card=card)

        assert result.conflicts == []
        assert result.vector_stores[0].embedding is None


class TestEmbeddingPairing:
    def test_mapped_feature_selects_the_embedding(self) -> None:
        store = _single_store(
            _embedding(feature="emb_a", model_id="model-a"),
            _embedding(feature="emb_b", model_id="model-b", dimension_size=384),
            _embedding(feature="emb_c", model_id="model-c"),
            _vectordb(mappings={"emb_b": "vec_b"}),
        )

        assert store.embedding == EmbeddingSpec(
            embedding_type="dense", provider="watsonx", model_id="model-b", dimension_size=384
        )
        assert store.column_mapping.vector == "vec_b"

    def test_two_mapped_models_pair_with_the_first_listed(self) -> None:
        store = _single_store(
            _embedding(feature="embeddings", model_id="model-1"),
            _embedding(feature="embeddings_alt", model_id="model-2"),
            _vectordb(mappings={"embeddings_alt": "vec_2", "embeddings": "vec_1"}),
        )

        assert store.embedding is not None
        assert store.embedding.model_id == "model-1"
        assert store.column_mapping.vector == "vec_1"

    @pytest.mark.parametrize("mappings", [None, {"id": "doc_id"}])
    def test_nearest_preceding_embedding_without_a_mapped_feature(self, mappings: dict[str, str] | None) -> None:
        store = _single_store(
            _embedding(model_id="far"),
            _embedding(model_id="near"),
            DataCardOperator(type="document_set"),
            _vectordb(mappings=mappings),
            _embedding(model_id="after"),
        )

        assert store.embedding is not None
        assert store.embedding.model_id == "near"
        assert store.column_mapping.vector is None

    def test_embedding_after_the_store_is_not_paired(self) -> None:
        assert _single_store(_vectordb(), _embedding()).embedding is None


class TestColumnMapping:
    def test_columns_come_from_explicit_mappings(self) -> None:
        store = _single_store(
            _embedding(),
            _vectordb(mappings={"id": "doc_id", "name": "title", "embeddings": "vec", "allowed_users": "acl"}),
        )

        assert store.column_mapping == ColumnMapping(
            document_id="doc_id", document_name="title", vector="vec", allowed_users="acl"
        )
        assert store.correlatable is True

    def test_text_and_sparse_columns(self) -> None:
        store = _single_store(_vectordb(mappings={"content": "body", "sparse_embeddings": "sparse"}))

        assert store.column_mapping == ColumnMapping(text="body", sparse="sparse")

    def test_no_mappings_leave_every_column_null_and_stay_correlatable(self) -> None:
        store = _single_store(_embedding(), _vectordb())

        assert store.column_mapping == ColumnMapping()
        assert store.correlatable is True

    def test_mappings_without_id_are_not_correlatable(self) -> None:
        assert _single_store(_embedding(), _vectordb(mappings={"embeddings": "vec"})).correlatable is False


class TestCardFields:
    @pytest.mark.parametrize(
        ("flag", "state", "protected"),
        [
            (True, AclState.PROTECTED, True),
            (False, AclState.UNPROTECTED, False),
            (None, AclState.UNKNOWN, True),
        ],
    )
    def test_acl_state_fails_closed(self, flag: bool | None, state: AclState, protected: bool) -> None:
        result = DerivativeResolution.resolve(card=DataCard(propagate_source_acls=flag))

        assert (result.acl_state, result.acl_protected) == (state, protected)

    def test_empty_card_has_no_stores_and_is_protected(self) -> None:
        result = DerivativeResolution.resolve(card=DataCard())

        assert (result.vector_stores, result.conflicts) == ([], [])
        assert (result.acl_state, result.acl_protected) == (AclState.UNKNOWN, True)

    def test_enterprise_card_keeps_hints_and_nulls(self) -> None:
        card = DataCard.from_dict(data=json.loads(_ENTERPRISE_FIXTURE.read_text(encoding="utf-8")))

        result = DerivativeResolution.resolve(card=card)

        assert result.acl_state is AclState.PROTECTED
        assert (result.purpose, result.summary, result.language) == (
            "Customer support knowledge base",
            "Support articles and runbooks",
            "en",
        )
        opensearch, milvus = result.vector_stores
        assert (opensearch.path, opensearch.connection, opensearch.add_sparse_vector) == ("support_v1", None, None)
        assert opensearch.embedding == EmbeddingSpec(
            embedding_type="dense", provider=None, model_id="ibm/slate-125m-english-rtrvr", dimension_size=768
        )
        assert opensearch.column_mapping == ColumnMapping(document_id="document_id", vector="vector_embeddings")
        assert (milvus.connection, milvus.add_sparse_vector) == ("milvus-eu", True)
        assert milvus.embedding is not None
        assert milvus.embedding.provider == "watsonx"
