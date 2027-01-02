# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Contract tests for the Chroma storage engine with the real client package.

The unit tests use a stand-in for the client. These tests check the behaviour of ``chromadb-client`` that the
engine depends on, including its private names. CI installs the ``chroma`` extra and runs the tests that need no
server.

The tests under "With a server" need a disposable Chroma server, named by ``DOCPIPE_TEST_CHROMA_HOST`` and
``DOCPIPE_TEST_CHROMA_PORT`` (default 8000), and are not run in CI: run them after every change of the pinned
version. Tests without what they need are skipped; a skip is not a pass.
"""

import json
import os
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("chromadb", reason="needs the 'chroma' extra")

from chromadb.api.models.Collection import Collection
from chromadb.api.shared_system_client import SharedSystemClient
from chromadb.config import Settings
from chromadb.telemetry import opentelemetry as chroma_telemetry
from chromadb.types import Collection as CollectionModel
from chromadb.utils import embedding_functions

from docpipe.core.operators.vectordb.adapters.outbound.chroma import client as chroma_client
from docpipe.core.operators.vectordb.adapters.outbound.chroma.batch_processor import ChromaBatchProcessor, chunk_pk
from docpipe.core.operators.vectordb.adapters.outbound.chroma.client import ConnectionSettings
from docpipe.core.operators.vectordb.adapters.outbound.chroma.client_pool import ChromaClientPool, ChromaLease
from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import ChromaConfig
from docpipe.core.operators.vectordb.adapters.outbound.chroma.index_manager import (
    ChromaIndexManager,
    collection_dimension,
    collection_metric,
    stored_embedding_function,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException

SERVER_HOST = os.getenv("DOCPIPE_TEST_CHROMA_HOST", "")
SERVER_PORT = int(os.getenv("DOCPIPE_TEST_CHROMA_PORT", "8000"))
needs_server = pytest.mark.skipif(not SERVER_HOST, reason="needs a server in DOCPIPE_TEST_CHROMA_HOST")

FEATURES = {"embeddings": {"type": "vector", "available_for_vector_db": True}, "name": {}, "note": {}}
MAPPINGS = [
    {"feature_name": "name", "mapped_column_name": "document_name"},
    {"feature_name": "note", "mapped_column_name": "note"},
]


class StubServer:
    """Answers the requests of a connection, and stalls where a test says so."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.should_stall: Callable[[int, str], bool] = lambda number, path: False
        self.release = threading.Event()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:
                stub.requests.append((self.path, {key.lower(): value for key, value in self.headers.items()}))
                if stub.should_stall(len(stub.requests), self.path):
                    stub.release.wait(30)
                    return
                if "/collections/" in self.path:
                    status, body = 404, {"error": "NotFoundError", "message": "missing"}
                else:
                    status, body = 200, stub.answer(self.path)
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args: Any) -> None:
                """Keep the test output clean."""

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._http.daemon_threads = True
        self.port = self._http.server_address[1]
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    @staticmethod
    def answer(path: str) -> dict[str, Any]:
        """Return the body for a request that the client sends while it connects."""
        if "identity" in path:
            return {"user_id": "u", "tenant": "default_tenant", "databases": ["default_database"]}
        if "/databases/" in path:
            return {"id": str(uuid.UUID(int=0)), "name": "default_database", "tenant": "default_tenant"}
        return {"name": "default_tenant"}

    def stop(self) -> None:
        """Release stalled requests and stop."""
        self.release.set()
        self._http.shutdown()
        self._http.server_close()


@pytest.fixture
def stub() -> Iterator[StubServer]:
    server = StubServer()
    yield server
    server.stop()


@pytest.fixture
def pool() -> Iterator[ChromaClientPool]:
    before = dict(SharedSystemClient._identifier_to_system)
    pool = ChromaClientPool()
    yield pool
    pool.close_all()
    assert before == SharedSystemClient._identifier_to_system  # nothing is left in the client's registry


def _config(**values: Any) -> ChromaConfig:
    return ChromaConfig.model_validate({"collection_name": "docs", **values})


def _connect(pool: ChromaClientPool, stub: StubServer, **values: Any) -> ChromaLease:
    return pool.acquire(config=_config(host="127.0.0.1", port=stub.port, **values))


# --- Without a server ---


def test_no_sdk_setting_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = ConnectionSettings.from_config(_config(auth_type="token", api_key="k"))
    expected = chroma_client.build_sdk_settings(settings=connection, max_connections=10).model_dump()
    for name in Settings.model_fields:
        monkeypatch.setenv(name.upper(), "[]")  # any value: invalid for most fields, so reading it would fail
    assert chroma_client.build_sdk_settings(settings=connection, max_connections=10).model_dump() == expected


def test_environment_cannot_change_the_connection(
    pool: ChromaClientPool, stub: StubServer, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".env").write_text("CHROMA_SERVER_HOST=other.example.com\nCHROMA_SERVER_HTTP_PORT=1\n")
    monkeypatch.chdir(tmp_path)
    for name, value in {
        "CHROMA_CLIENT_AUTH_PROVIDER": "chromadb.auth.token_authn.TokenAuthClientProvider",
        "CHROMA_CLIENT_AUTH_CREDENTIALS": "leaked",
        "CHROMA_SERVER_HEADERS": '{"Authorization": "Bearer leaked"}',
        "CHROMA_SERVER_SSL_VERIFY": "false",
        "CHROMA_SERVER_HOST": "other.example.com",
        "CHROMA_OTEL_GRANULARITY": "all",
        "CHROMA_OTEL_COLLECTION_ENDPOINT": "http://127.0.0.1:1",
        "ANONYMIZED_TELEMETRY": "true",
    }.items():
        monkeypatch.setenv(name, value)
    lease = _connect(pool, stub, auth_type="token", api_key="own", auth_header="x-chroma-token")
    settings = lease.client.get_settings()
    assert settings.chroma_server_ssl_verify is None
    assert settings.anonymized_telemetry is False
    assert chroma_telemetry.tracer is None
    assert len(stub.requests) == 3
    assert "leaked" not in str(stub.requests)
    assert "authorization" not in str(stub.requests)


@pytest.mark.parametrize(("header", "expected"), [("authorization", "Bearer s3cret"), ("x-chroma-token", "s3cret")])
def test_every_request_carries_the_token(pool: ChromaClientPool, stub: StubServer, header: str, expected: str) -> None:
    _connect(pool, stub, auth_type="token", api_key="s3cret", auth_header=header)  # pragma: allowlist secret
    other = {"authorization", "x-chroma-token"} - {header}
    for _, headers in stub.requests:
        assert headers[header] == expected
        assert not other & set(headers)


@pytest.mark.parametrize(
    ("host", "secure", "expected"),
    [
        ("http-proxy.example.com", False, "http://http-proxy.example.com:8000/api/v2"),
        ("https.example.com", True, "https://https.example.com:8000/api/v2"),
        ("::1", False, "http://[::1]:8000/api/v2"),
    ],
)
def test_url(host: str, secure: bool, expected: str) -> None:
    from chromadb.api.fastapi import FastAPI

    settings = chroma_client.build_sdk_settings(
        settings=ConnectionSettings.from_config(_config(host=host, secure=secure)), max_connections=10
    )
    assert expected == FastAPI.resolve_url(
        chroma_server_host=settings.chroma_server_host,
        chroma_server_http_port=settings.chroma_server_http_port,
        chroma_server_ssl_enabled=settings.chroma_server_ssl_enabled,
        default_api_path=settings.chroma_server_api_default_path,
    )


@pytest.mark.parametrize("stalled_request", [1, 2, 3])
def test_stall_while_connecting(pool: ChromaClientPool, stub: StubServer, stalled_request: int) -> None:
    stub.should_stall = lambda number, path: number >= stalled_request
    threads = {thread for thread in threading.enumerate() if "process_request" not in thread.name}
    started = time.monotonic()
    with pytest.raises(DocpipeException, match=f"127.0.0.1:{stub.port}") as error:
        _connect(pool, stub, timeout=1)
    assert error.value.status_code == 503
    assert time.monotonic() - started < 10  # the stub stalls for 30 seconds; the margin is for slow CI runners
    left = {thread for thread in threading.enumerate() if "process_request" not in thread.name} - threads
    assert not left


def test_refused_connection(pool: ChromaClientPool, stub: StubServer) -> None:
    stub.stop()
    with pytest.raises(DocpipeException, match=f"127.0.0.1:{stub.port}") as error:
        _connect(pool, stub, timeout=1)
    assert error.value.status_code == 503


def test_stalled_request_does_not_block_the_others(pool: ChromaClientPool, stub: StubServer) -> None:
    lease = _connect(pool, stub, timeout=2)
    stub.should_stall = lambda number, path: path.endswith("/stalled")

    def look_up(name: str) -> tuple[str, float]:
        started = time.monotonic()
        try:
            lease.run(lambda: lease.client.get_collection(name=name, embedding_function=None))
        except Exception as exc:
            return chroma_client.classify_failure(exc), time.monotonic() - started
        return "found", time.monotonic() - started

    with ThreadPoolExecutor(5) as threads:
        (stalled_kind, stalled_time), *others = threads.map(look_up, ["stalled", "a", "b", "c", "d"])
    assert stalled_kind == "temporary"
    assert 1.5 < stalled_time < 10
    assert {kind for kind, _ in others} == {"persistent"}
    assert max(seconds for _, seconds in others) < stalled_time


def test_collection_fields_are_readable() -> None:
    function = {"type": "known", "name": "some_function", "config": {}}
    model = CollectionModel(
        id=uuid.uuid4(),
        name="docs",
        configuration_json={"hnsw": {"space": "l2"}},
        serialized_schema={"defaults": {"float_list": [{"config": {"embedding_function": function}}]}},
        metadata=None,
        dimension=384,
        tenant="default_tenant",
        database="default_database",
    )
    collection = Collection(client=None, model=model, embedding_function=None)
    assert collection_metric(collection) == "l2"
    assert collection_dimension(collection) == 384
    assert stored_embedding_function(collection) == "some_function"


# --- With a server ---


class Store:
    """The storage engine as the adapter wires it."""

    def __init__(self, *, pool: ChromaClientPool, **values: Any) -> None:
        self.config = _config(
            **{
                "host": SERVER_HOST,
                "port": SERVER_PORT,
                "collection_name": f"docpipe-{uuid.uuid4().hex}",
                "available_features": FEATURES,
                "feature_mappings": MAPPINGS,
                **values,
            }
        )
        self.lease = pool.acquire(config=self.config)
        self.manager = ChromaIndexManager(lease=self.lease, config=self.config)
        self.processor = ChromaBatchProcessor(lease=self.lease, index_manager=self.manager, config=self.config)

    def prepare(self) -> "Store":
        """Create the collection."""
        self.manager.create_collection(dimension=3)
        self.processor.dimension = 3
        return self

    def rows(self, file_id: str) -> list[dict[str, Any]]:
        """Return the stored records of a document."""
        return self.processor.query_by_doc_names(doc_names=[file_id])


def _chunks(file_id: str, count: int, **row: Any) -> list[tuple[str, dict[str, Any]]]:
    return [
        (
            chunk_pk(file_id=file_id, chunk_index=index),
            {"id": file_id, "name": file_id, "content": f"text {index}", "embeddings": [0.1, 0.2, 0.3], **row},
        )
        for index in range(count)
    ]


@pytest.fixture
def make_store(pool: ChromaClientPool) -> Iterator[Callable[..., Store]]:
    stores: list[Store] = []

    def build(**values: Any) -> Store:
        stores.append(Store(pool=pool, **values))
        return stores[-1]

    yield build
    for name in {store.config.collection_name for store in stores}:
        if any(item.name == name for item in stores[0].lease.client.list_collections()):
            stores[0].lease.client.delete_collection(name)


@needs_server
def test_values_round_trip_and_are_cleared(make_store: Callable[..., Store]) -> None:
    store = make_store().prepare()
    values = ["x", True, 5, 2.5, [1, 2], ["a", "b"], [1.5, 2.5], [True, False]]
    documents = [
        (pk, {**row, "note": value}) for (pk, row), value in zip(_chunks("a.pdf", len(values)), values, strict=True)
    ]
    assert store.processor.index_documents(documents=documents) == (len(values), [])
    assert [row["note"] for row in store.rows("a.pdf")] == values

    nested = _chunks("a.pdf", len(values), note=[1.0, float("nan")])
    assert store.processor.index_documents(documents=nested) == (len(values), [])
    assert {row["note"] for row in store.rows("a.pdf")} == {"[1.0, null]"}

    cleared = _chunks("a.pdf", len(values), note=None, content="")
    assert store.processor.index_documents(documents=cleared) == (len(values), [])
    rows = store.rows("a.pdf")
    assert not any("note" in row for row in rows)
    assert {row["document"] for row in rows} == {""}


@needs_server
def test_rejected_record_is_isolated(make_store: Callable[..., Store]) -> None:
    store = make_store().prepare()
    documents = _chunks("a.pdf", 50)
    documents[7] = ("", documents[7][1])  # the server or the client refuses an empty ID
    documents[9][1]["note"] = "\ud800"  # and text that is not valid Unicode
    succeeded, failures = store.processor.index_documents(documents=documents)
    assert succeeded + len(failures) == 50
    assert documents[9][0] in {item["index"]["_id"] for item in failures}
    assert store.processor.get_document_count() == succeeded >= 48


@needs_server
def test_lookup_and_deletion(make_store: Callable[..., Store]) -> None:
    store = make_store().prepare()
    expected = {f"{number}.pdf": 25 for number in range(100)}
    documents = [chunk for file_id, count in expected.items() for chunk in _chunks(file_id, count)]
    documents.append(("whole-document", documents[0][1] | {"id": "whole.pdf"}))
    assert store.processor.index_documents(documents=documents) == (2501, [])

    found = store.processor.get_chunk_ids_for_documents(file_ids=[*expected, "whole.pdf", "unknown.pdf"])
    assert found.pop("whole.pdf") == {"whole-document"}
    assert {file_id: len(pks) for file_id, pks in found.items()} == expected

    surplus = sorted(found["0.pdf"])[:4]
    assert store.processor.delete_documents_by_ids(pks=surplus) == (4, 0)
    assert store.processor.get_document_count() == 2497


@needs_server
def test_ten_threads_share_one_client(make_store: Callable[..., Store]) -> None:
    name = make_store().prepare().config.collection_name

    def write(position: int) -> tuple[Any, bool]:
        store = make_store(collection_name=name).prepare()
        file_id = f"{position}.pdf"
        succeeded, _ = store.processor.index_documents(documents=_chunks(file_id, 300, note=position))
        own = store.rows(file_id)
        return store.lease.client, succeeded == len(own) == 300 and {row["note"] for row in own} == {position}

    with ThreadPoolExecutor(10) as threads:
        results = list(threads.map(write, range(10)))
    assert all(ok for _, ok in results)
    assert len({id(client) for client, _ in results}) == 1


@needs_server
def test_existing_collection_is_checked(make_store: Callable[..., Store]) -> None:
    store = make_store(distance_metric="l2", index_parameters={"ef_construction": 50}).prepare()
    store.processor.index_documents(documents=_chunks("a.pdf", 1))
    name = store.config.collection_name
    with pytest.raises(DocpipeException, match=r"'l2'.*'cosine'"):
        make_store(collection_name=name).manager.validate_collection(dimension=3)
    with pytest.raises(DocpipeException, match=r"3.*768"):
        make_store(collection_name=name, distance_metric="l2").manager.validate_collection(dimension=768)


@needs_server
def test_stored_embedding_function_is_rejected_and_not_built(
    make_store: Callable[..., Store], monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[str] = []

    class Recorder(embedding_functions.EmbeddingFunction[Any]):  # type: ignore[misc]
        def __init__(self) -> None:
            """Take no settings."""

        def __call__(self, input: Any) -> Any:
            built.append("called")
            return [[0.0, 0.0, 0.0] for _ in input]

        @staticmethod
        def name() -> str:
            return "docpipe_recorder"

        @staticmethod
        def build_from_config(config: dict[str, Any]) -> "Recorder":
            built.append("built")
            return Recorder()

        def get_config(self) -> dict[str, Any]:
            return {}

    monkeypatch.setitem(embedding_functions.known_embedding_functions, "docpipe_recorder", Recorder)
    store = make_store()
    store.lease.client.create_collection(store.config.collection_name, embedding_function=Recorder())
    built.clear()
    for use in (
        lambda: make_store(collection_name=store.config.collection_name).prepare(),
        lambda: store.processor.index_documents(documents=_chunks("a.pdf", 1)),
        lambda: store.processor.get_chunk_ids_for_documents(file_ids=["a.pdf"]),
        lambda: store.processor.delete_documents_by_ids(pks=["x"]),
    ):
        with pytest.raises(DocpipeException, match="docpipe_recorder") as error:
            use()
        assert error.value.status_code == 400
    assert built == []
