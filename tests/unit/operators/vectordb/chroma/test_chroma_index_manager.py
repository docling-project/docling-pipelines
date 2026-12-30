# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the collection lifecycle."""

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest

from docpipe.exceptions.docpipe_exceptions import DocpipeException

from .conftest import Store, chunks
from .fakes import FakeServer

_COSINE = {"hnsw": {"space": "cosine"}}
_FUNCTION = {"type": "known", "name": "some_function", "config": {}}


def test_create_sends_metric_and_index_parameters(server: FakeServer, make_store: Callable[..., Store]) -> None:
    store = make_store(distance_metric="ip", index_parameters={"sync_threshold": 5000})
    assert store.manager.get_collection() is None
    store.prepare()
    assert server.requests("get_or_create_collection") == [{"hnsw": {"space": "ip", "sync_threshold": 5000}}]
    assert store.manager.get_collection() is not None


def test_cloud_collection_leaves_out_index_parameters(server: FakeServer, make_store: Callable[..., Store]) -> None:
    make_store(connection_type="cloud", api_key="k", index_parameters={"ef_search": 10}).prepare()
    assert server.requests("get_or_create_collection") == [{"spann": {"space": "cosine"}}]


def test_concurrent_creation_converges(server: FakeServer, make_store: Callable[..., Store]) -> None:
    def write(position: int) -> int:
        return make_store().prepare().write(chunks(file_id=f"{position}.pdf"))[0]

    with ThreadPoolExecutor(10) as threads:
        assert list(threads.map(write, range(10))) == [3] * 10
    assert server.collections["docs"].count() == 30


def test_metric_mismatch(server: FakeServer, make_store: Callable[..., Store]) -> None:
    server.add_collection(name="docs", configuration={"hnsw": {"space": "l2"}})
    with pytest.raises(DocpipeException, match=r"'l2'.*'cosine'") as error:
        make_store().manager.validate_collection(dimension=3)
    assert error.value.status_code == 400
    with pytest.raises(DocpipeException, match="'l2'"):  # lost a creation race against another configuration
        make_store().prepare()


def test_unknown_metric_is_rejected(server: FakeServer, make_store: Callable[..., Store]) -> None:
    server.add_collection(name="docs", configuration={})
    with pytest.raises(DocpipeException, match="did not report the distance metric") as error:
        make_store().manager.validate_collection(dimension=3)
    assert error.value.status_code == 400


@pytest.mark.parametrize("missing", ["_model", "dimension", "serialized_schema"])
def test_unsupported_client_is_rejected(server: FakeServer, make_store: Callable[..., Store], missing: str) -> None:
    collection = server.add_collection(name="docs", configuration=_COSINE)
    delattr(collection if missing == "_model" else collection._model, missing)
    with pytest.raises(DocpipeException, match="installed Chroma client is not supported") as error:
        make_store().manager.validate_collection(dimension=3)
    assert error.value.status_code == 400


def test_dimension_mismatch(server: FakeServer, make_store: Callable[..., Store]) -> None:
    collection = server.add_collection(name="docs", configuration=_COSINE)
    store = make_store()
    store.manager.validate_collection(dimension=768)  # empty collection
    collection._model.dimension = 384
    with pytest.raises(DocpipeException, match=r"384.*768"):
        store.manager.validate_collection(dimension=768)


def test_missing_collection(server: FakeServer, make_store: Callable[..., Store]) -> None:
    with pytest.raises(DocpipeException, match="does not exist"):
        make_store().manager.validate_collection(dimension=3)


def test_unreachable_server_is_not_a_missing_collection(server: FakeServer, make_store: Callable[..., Store]) -> None:
    store = make_store()

    def fail() -> None:
        raise httpx.ConnectError("gone")

    server.on_get = fail
    with pytest.raises(DocpipeException, match="Failed to open") as error:
        store.manager.get_collection()
    assert error.value.status_code == 503


@pytest.mark.parametrize(
    ("configuration", "schema"),
    [
        ({**_COSINE, "embedding_function": _FUNCTION}, None),
        (_COSINE, {"defaults": {"float_list": [{"config": {"embedding_function": _FUNCTION}}]}}),
    ],
)
def test_stored_embedding_function_is_rejected(
    server: FakeServer, make_store: Callable[..., Store], configuration: dict[str, Any], schema: Any
) -> None:
    server.add_collection(name="docs", configuration=configuration)._model.serialized_schema = schema
    for use in (
        lambda store: store.manager.get_collection(),
        lambda store: store.prepare(),
        lambda store: store.write(chunks()),
    ):
        with pytest.raises(DocpipeException, match="some_function") as error:
            use(make_store())
        assert error.value.status_code == 400
    assert server.requests("upsert") == []


@pytest.mark.parametrize("stored", ["name", {"name": "x"}, {"type": "new"}, {"type": None}])
def test_unrecognized_embedding_function_is_rejected(
    server: FakeServer, make_store: Callable[..., Store], stored: Any
) -> None:
    server.add_collection(name="docs", configuration={**_COSINE, "embedding_function": stored})
    with pytest.raises(DocpipeException, match="stores the embedding function"):
        make_store().manager.get_collection()


@pytest.mark.parametrize("stored", [None, {}, {"type": "legacy"}, {"type": "unknown"}])
def test_collection_without_an_embedding_function_is_accepted(
    server: FakeServer, make_store: Callable[..., Store], stored: Any
) -> None:
    configuration = json.loads(json.dumps({**_COSINE, "embedding_function": stored}))
    server.add_collection(name="docs", configuration=configuration)
    assert make_store().manager.get_collection() is not None
