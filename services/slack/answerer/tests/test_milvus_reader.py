# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the channel-scoped Milvus vector reader adapter."""

from dataclasses import dataclass
from typing import Any

import pytest

from slack_answerer.adapters.milvus_reader import (
    METRIC_CHANNEL_MISMATCH_DROPPED,
    MilvusVectorReadAdapter,
)
from slack_answerer.domain.exceptions import MalformedChannelIdError
from slack_common.metrics import MetricsRegistry


class FakeMilvusClient:
    """Fake MilvusClient that tracks search calls and returns scripted results."""

    def __init__(
        self,
        *,
        collections: set[str] | None = None,
        search_results: list[Any] | None = None,
        raise_on_search: Exception | None = None,
        raise_on_has_collection: Exception | None = None,
    ) -> None:
        self.collections = collections if collections is not None else {"slack_messages"}
        self.search_results = search_results if search_results is not None else []
        self.raise_on_search = raise_on_search
        self.raise_on_has_collection = raise_on_has_collection
        self.searches: list[dict[str, Any]] = []

    def has_collection(self, *, collection_name: str) -> bool:
        """Return whether the collection is in the set of known collections."""
        if self.raise_on_has_collection:
            raise self.raise_on_has_collection
        return collection_name in self.collections

    def search(
        self,
        *,
        collection_name: str,
        data: list[list[float]],
        filter: str,
        limit: int,
        output_fields: list[str],
    ) -> list[list[Any]]:
        """Record the call and return scripted results or raise."""
        self.searches.append(
            {
                "collection_name": collection_name,
                "data": data,
                "filter": filter,
                "limit": limit,
                "output_fields": output_fields,
            }
        )
        if self.raise_on_search:
            raise self.raise_on_search
        return [self.search_results]


@dataclass
class FakeMilvusHit:
    """Object-style hit with entity attribute."""

    entity: dict[str, Any]
    distance: float = 0.85


def test_search_with_valid_channel_and_group_constructs_filter() -> None:
    client = FakeMilvusClient(
        search_results=[
            {
                "pk": "pk1",
                "distance": 0.85,
                "entity": {
                    "pk": "pk1",
                    "channel_id": "C0123ABC",
                    "message_ts": "1700000000.000100",
                    "thread_ts": "1700000000.000100",
                    "text": "Hello world in channel",
                    "permalink": "https://slack.com/archives/C0123ABC/p1700000000000100",
                    "author_id": "U1234",
                    "source_id": "slack://C0123ABC/message/1700000000.000100",
                },
            }
        ]
    )
    adapter = MilvusVectorReadAdapter(client=client)

    results = adapter.search(
        collection="slack_messages",
        channel_id="C0123ABC",
        vector=[0.1, 0.2, 0.3],
        top_k=5,
        min_score=0.5,
    )

    assert len(results) == 1
    assert results[0].pk == "pk1"
    assert results[0].channel_id == "C0123ABC"
    assert results[0].content == "Hello world in channel"
    assert results[0].score == 0.85
    assert len(client.searches) == 1
    assert client.searches[0]["filter"] == 'channel_id == "C0123ABC"'

    # Group channel should also be accepted
    group_client = FakeMilvusClient(
        search_results=[
            {
                "pk": "pk2",
                "distance": 0.90,
                "entity": {
                    "pk": "pk2",
                    "channel_id": "G9876XYZ",
                    "message_ts": "1700000001.000100",
                    "text": "Private channel message",
                },
            }
        ]
    )
    group_adapter = MilvusVectorReadAdapter(client=group_client)
    group_results = group_adapter.search(
        collection="slack_messages",
        channel_id="G9876XYZ",
        vector=[0.1, 0.2, 0.3],
    )
    assert len(group_results) == 1
    assert group_results[0].channel_id == "G9876XYZ"
    assert group_client.searches[0]["filter"] == 'channel_id == "G9876XYZ"'


def test_search_with_object_style_hits() -> None:
    hit = FakeMilvusHit(
        distance=0.92,
        entity={
            "id": "pk_obj",
            "channel_id": "C0123ABC",
            "message_ts": "1700000002.000100",
            "content": "Object style hit text",
        },
    )
    client = FakeMilvusClient(search_results=[hit])
    adapter = MilvusVectorReadAdapter(client=client)

    results = adapter.search(
        collection="slack_messages",
        channel_id="C0123ABC",
        vector=[0.1, 0.2, 0.3],
    )
    assert len(results) == 1
    assert results[0].pk == "pk_obj"
    assert results[0].content == "Object style hit text"
    assert results[0].score == 0.92


@pytest.mark.parametrize(
    "malformed_channel_id",
    [
        "",
        "D012345",  # Direct message (im) refused
        "MP012345",  # mpim refused
        "U012345",  # User ID refused
        "C0123; DROP TABLE",
        "invalid_channel!",
        "c0123",  # Lowercase not matching ^[CG][A-Z0-9]+$
    ],
)
def test_malformed_channel_id_raises_and_never_searches(malformed_channel_id: str) -> None:
    client = FakeMilvusClient()
    adapter = MilvusVectorReadAdapter(client=client)

    with pytest.raises(MalformedChannelIdError):
        adapter.search(
            collection="slack_messages",
            channel_id=malformed_channel_id,
            vector=[0.1, 0.2, 0.3],
        )

    assert len(client.searches) == 0


def test_missing_collection_returns_empty_results_gracefully() -> None:
    client = FakeMilvusClient(collections=set())  # no collections
    adapter = MilvusVectorReadAdapter(client=client)

    results = adapter.search(
        collection="slack_messages",
        channel_id="C0123ABC",
        vector=[0.1, 0.2, 0.3],
    )

    assert results == []
    assert len(client.searches) == 0


class NotReadyError(Exception):
    """Stands in for a pymilvus ``MilvusException`` carrying an error ``code``."""

    def __init__(self, code: int) -> None:
        super().__init__(f"code={code}")
        self.code = code


class LoadStateClient(FakeMilvusClient):
    """Fake MilvusClient that also reports the collection load state."""

    def __init__(self, *, state: Any, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.state = state

    def get_load_state(self, *, collection_name: str) -> dict[str, Any]:
        """Return the scripted load state."""
        return {"state": self.state}


def _search(client: Any) -> list[Any]:
    return MilvusVectorReadAdapter(client=client).search(
        collection="slack_messages", channel_id="C0123ABC", vector=[0.1, 0.2, 0.3]
    )


def test_a_has_collection_outage_is_raised_not_answered_as_empty_history() -> None:
    client = FakeMilvusClient(raise_on_has_collection=ConnectionError("Cannot reach Milvus"))

    with pytest.raises(ConnectionError):
        _search(client)

    assert len(client.searches) == 0


def test_a_search_outage_is_raised_not_answered_as_empty_history() -> None:
    client = FakeMilvusClient(raise_on_search=TimeoutError("deadline exceeded"))

    with pytest.raises(TimeoutError):
        _search(client)

    assert len(client.searches) == 1


@pytest.mark.parametrize("code", [100, 101, 700])
def test_a_not_loaded_or_not_indexed_search_error_is_empty_history(code: int) -> None:
    client = FakeMilvusClient(raise_on_search=NotReadyError(code))

    assert _search(client) == []
    assert len(client.searches) == 1


def test_an_unrelated_milvus_error_code_is_raised() -> None:
    client = FakeMilvusClient(raise_on_search=NotReadyError(65535))

    with pytest.raises(NotReadyError):
        _search(client)


@pytest.mark.parametrize("state", ["NotLoad", "Loading", "NotExist"])
def test_a_collection_that_is_not_loaded_is_empty_history_without_searching(state: str) -> None:
    client = LoadStateClient(state=state)

    assert _search(client) == []
    assert client.searches == []


def test_a_loaded_collection_is_searched() -> None:
    class State:
        name = "Loaded"

    client = LoadStateClient(state=State(), search_results=[])

    assert _search(client) == []
    assert len(client.searches) == 1


def test_empty_search_results_handled_gracefully() -> None:
    client = FakeMilvusClient(search_results=[])
    adapter = MilvusVectorReadAdapter(client=client)

    results = adapter.search(
        collection="slack_messages",
        channel_id="C0123ABC",
        vector=[0.1, 0.2, 0.3],
    )
    assert results == []


def test_mismatching_channel_id_row_is_dropped_and_counted() -> None:
    metrics = MetricsRegistry()
    client = FakeMilvusClient(
        search_results=[
            {
                "pk": "pk_other",
                "distance": 0.95,
                "entity": {
                    "pk": "pk_other",
                    "channel_id": "C9999OTHER",  # Leaked row from another channel
                    "message_ts": "1700000000.000100",
                    "text": "Confidential message from other channel",
                },
            },
            {
                "pk": "pk_correct",
                "distance": 0.88,
                "entity": {
                    "pk": "pk_correct",
                    "channel_id": "C0123ABC",
                    "message_ts": "1700000000.000200",
                    "text": "Correct message",
                },
            },
        ]
    )
    adapter = MilvusVectorReadAdapter(client=client, metrics=metrics)

    results = adapter.search(
        collection="slack_messages",
        channel_id="C0123ABC",
        vector=[0.1, 0.2, 0.3],
        min_score=0.5,
    )

    assert len(results) == 1
    assert results[0].pk == "pk_correct"
    assert results[0].channel_id == "C0123ABC"
    assert metrics.value(METRIC_CHANNEL_MISMATCH_DROPPED) == 1.0


def test_score_threshold_filters_out_weak_hits() -> None:
    client = FakeMilvusClient(
        search_results=[
            {
                "pk": "pk_weak",
                "distance": 0.40,
                "entity": {
                    "pk": "pk_weak",
                    "channel_id": "C0123ABC",
                    "message_ts": "1700000000.000100",
                    "text": "Weak match",
                },
            },
            {
                "pk": "pk_strong",
                "distance": 0.80,
                "entity": {
                    "pk": "pk_strong",
                    "channel_id": "C0123ABC",
                    "message_ts": "1700000000.000200",
                    "text": "Strong match",
                },
            },
        ]
    )
    adapter = MilvusVectorReadAdapter(client=client)

    results = adapter.search(
        collection="slack_messages",
        channel_id="C0123ABC",
        vector=[0.1, 0.2, 0.3],
        min_score=0.60,
    )

    assert len(results) == 1
    assert results[0].pk == "pk_strong"
