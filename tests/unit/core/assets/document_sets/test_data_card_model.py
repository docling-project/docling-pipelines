# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Contract tests for the data card model against an enterprise-shaped card."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardChunkDetails,
    DataCardCurator,
    DataCardDerivativeStore,
    DataCardDocuments,
    DataCardEmbedding,
    DataCardFeatureMapping,
    DataCardFlow,
    DataCardFlowDetails,
    DataCardJob,
    DataCardOperator,
    DataCardRun,
    DataCardSource,
)

_FIXTURE = Path(__file__).parent / "fixtures" / "enterprise_data_card.json"

# Keys of the fixture that the model does not define. They must not survive a round trip.
_ENTERPRISE_ONLY_KEYS = {"resource_key", "container_id", "link_names", "vector_params"}


@pytest.fixture
def enterprise_card() -> dict[str, Any]:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _strip(*, value: Any) -> Any:
    """Return the value without the keys the model does not define."""
    if isinstance(value, dict):
        return {key: _strip(value=item) for key, item in value.items() if key not in _ENTERPRISE_ONLY_KEYS}
    if isinstance(value, list):
        return [_strip(value=item) for item in value]
    return value


def _subset(*, expected: Any, actual: Any) -> bool:
    """True when every key and item of expected is present and equal in actual."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _subset(expected=item, actual=actual[key]) for key, item in expected.items()
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(expected) == len(actual)
            and all(_subset(expected=e, actual=a) for e, a in zip(expected, actual, strict=True))
        )
    return type(expected) is type(actual) and bool(expected == actual)


def _operators(*, card: DataCard) -> list:
    return card.flows[0].details.jobs[0].runs[0].operators


class TestEnterpriseCardRoundTrip:
    def test_every_documented_field_survives(self, enterprise_card: dict[str, Any]) -> None:
        result = DataCard.from_dict(data=enterprise_card).to_dict()

        assert _subset(expected=_strip(value=enterprise_card), actual=result)

    def test_unknown_keys_are_dropped(self, enterprise_card: dict[str, Any]) -> None:
        serialized = json.dumps(DataCard.from_dict(data=enterprise_card).to_dict())

        for key in _ENTERPRISE_ONLY_KEYS:
            assert key not in serialized

    def test_flow_type_of_enterprise_card_is_preserved(self, enterprise_card: dict[str, Any]) -> None:
        card = DataCard.from_dict(data=enterprise_card)

        assert card.flows[0].type == "ibm_udp_flow"
        assert card.flows[0].details.jobs[0].name == "Nightly load"

    def test_serializing_twice_is_stable(self, enterprise_card: dict[str, Any]) -> None:
        once = DataCard.from_dict(data=enterprise_card).to_dict()

        assert DataCard.from_dict(data=once).to_dict() == once


class TestFieldsAbsentFromEnterpriseCards:
    def test_embedding_without_provider_loads_null(self, enterprise_card: dict[str, Any]) -> None:
        embeddings = _operators(card=DataCard.from_dict(data=enterprise_card))[2].embeddings

        assert embeddings[0].provider is None
        assert embeddings[1].provider == "watsonx"

    def test_derivative_store_without_oss_fields_loads_null(self, enterprise_card: dict[str, Any]) -> None:
        store = _operators(card=DataCard.from_dict(data=enterprise_card))[3].derivative_store

        assert store is not None
        assert store.connection is None
        assert store.add_sparse_vector is None
        assert store.similarity is None

    def test_derivative_store_with_oss_fields(self, enterprise_card: dict[str, Any]) -> None:
        store = _operators(card=DataCard.from_dict(data=enterprise_card))[4].derivative_store

        assert store is not None
        assert store.connection == "milvus-eu"
        assert store.add_sparse_vector is True
        assert store.feature_mappings is None


class TestFeatureMappings:
    def test_mappings_round_trip(self, enterprise_card: dict[str, Any]) -> None:
        store = _operators(card=DataCard.from_dict(data=enterprise_card))[3].derivative_store

        assert store is not None
        assert store.to_dict()["feature_mappings"] == [
            {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
            {"feature_name": "id", "mapped_column_name": "document_id"},
        ]

    def test_non_list_loads_as_null(self) -> None:
        store = DataCardDerivativeStore.from_dict(data={"name": "opensearch", "feature_mappings": "bad"})

        assert store is not None
        assert store.feature_mappings is None

    def test_non_object_items_are_dropped(self) -> None:
        store = DataCardDerivativeStore.from_dict(
            data={"feature_mappings": ["x", 3, {"feature_name": "id", "mapped_column_name": "document_id"}]}
        )

        assert store is not None
        assert store.feature_mappings is not None
        assert [m.to_dict() for m in store.feature_mappings] == [
            {"feature_name": "id", "mapped_column_name": "document_id"}
        ]

    def test_empty_list_stays_empty(self) -> None:
        store = DataCardDerivativeStore.from_dict(data={"feature_mappings": []})

        assert store is not None
        assert store.feature_mappings == []

    def test_entity_tables_round_trip_and_junk_is_dropped(self) -> None:
        tables = [{"name": "entity_Invoice", "path": "docpipe_entities.entity_Invoice"}]

        store = DataCardDerivativeStore.from_dict(data={"name": "postgres", "entities": ["x", *tables]})

        assert store is not None
        assert store.to_dict()["entities"] == tables

    @pytest.mark.parametrize("data", [{}, {"entities": "bad"}])
    def test_store_without_entity_tables(self, data: dict) -> None:
        store = DataCardDerivativeStore.from_dict(data=data)

        assert store is not None
        assert store.entities is None


class TestLenientLoading:
    def test_input_is_not_mutated(self, enterprise_card: dict[str, Any]) -> None:
        before = deepcopy(enterprise_card)

        DataCard.from_dict(data=enterprise_card)

        assert enterprise_card == before

    def test_empty_dictionary_loads_empty_card(self) -> None:
        assert DataCard.from_dict(data={}) == DataCard()

    @pytest.mark.parametrize(
        "model",
        [
            DataCard,
            DataCardFlow,
            DataCardFlowDetails,
            DataCardJob,
            DataCardRun,
            DataCardOperator,
            DataCardSource,
            DataCardEmbedding,
            DataCardFeatureMapping,
        ],
    )
    @pytest.mark.parametrize("value", [None, "text", 7, ["a"], True])
    def test_value_that_is_not_a_dictionary_loads_empty(self, model: Any, value: Any) -> None:
        assert model.from_dict(data=value) == model()

    @pytest.mark.parametrize(
        "model", [DataCardCurator, DataCardDocuments, DataCardChunkDetails, DataCardDerivativeStore]
    )
    @pytest.mark.parametrize("value", [None, "text", 7, ["a"], True])
    def test_optional_value_that_is_not_a_dictionary_loads_as_none(self, model: Any, value: Any) -> None:
        assert model.from_dict(data=value) is None

    def test_leaf_comparison_distinguishes_a_boolean_from_an_integer(self) -> None:
        assert not _subset(expected=1, actual=True)
        assert not _subset(expected=0, actual=False)
        assert _subset(expected=True, actual=True)
