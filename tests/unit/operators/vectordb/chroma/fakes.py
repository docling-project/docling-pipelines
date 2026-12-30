# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""In-memory stand-in for the Chroma SDK, so the tests run without the optional ``chroma`` extra.

It enforces the rules of chromadb-client 1.5.9 that the adapter depends on: the request size limit, unique IDs,
metadata types, reserved keys, null metadata values that clear a stored key, and an omitted document that keeps the
stored one.
"""

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from time import sleep as real_sleep  # the fixture replaces time.sleep
from types import ModuleType, SimpleNamespace
from typing import Any, ClassVar

import numpy as np


class ChromaError(Exception):
    """Base SDK error."""

    status = 400

    def code(self) -> int:
        """Return the HTTP status."""
        return self.status


class NotFoundError(ChromaError):
    """Missing resource."""

    status = 404


class InvalidArgumentError(ChromaError):
    """Rejected content."""


class RateLimitError(ChromaError):
    """Too many requests."""

    status = 429


class ChromaAuthError(ChromaError):
    """Refused credentials."""

    status = 403


class InternalError(ChromaError):
    """Server failure."""

    status = 500


def _check_metadata(metadata: dict[str, Any]) -> None:
    """Apply the SDK's metadata rules."""
    if not metadata:
        raise ValueError("Expected metadata to be a non-empty dict")
    for key, value in metadata.items():
        if key == "chroma:document":
            raise ValueError("reserved key")
        if isinstance(value, list):
            if not value or len({type(item) for item in value}) != 1 or not isinstance(value[0], (str, int, float)):
                raise ValueError(f"invalid list for {key}")
        elif value is not None and not isinstance(value, (str, int, float, bool)):
            raise ValueError(f"invalid value for {key}")


class FakeCollection:
    """A collection with the methods the adapter calls."""

    def __init__(self, *, name: str, configuration: dict[str, Any], server: "FakeServer") -> None:
        self.name = name
        self.configuration_json = configuration
        self._model = SimpleNamespace(dimension=None, serialized_schema=None)
        self.records: dict[str, dict[str, Any]] = {}
        self._server = server

    @property
    def configuration(self) -> Any:
        """Fail: the SDK would build a stored embedding function here."""
        raise AssertionError("collection.configuration must not be read")

    @property
    def schema(self) -> Any:
        """Fail: the SDK would build a stored embedding function here."""
        raise AssertionError("collection.schema must not be read")

    def upsert(self, *, ids: list[str], embeddings: list[Any], metadatas: list[Any], documents: Any) -> None:
        """Write all records or none."""
        with self._server.request("upsert", len(ids)):
            self._upsert(ids=ids, embeddings=embeddings, metadatas=metadatas, documents=documents)

    def _upsert(self, *, ids: list[str], embeddings: list[Any], metadatas: list[Any], documents: Any) -> None:
        if len(ids) > self._server.max_batch_size:
            raise ValueError("Batch size exceeds maximum batch size")
        if len(set(ids)) != len(ids):
            raise ValueError("Expected IDs to be unique")
        for embedding, metadata in zip(embeddings, metadatas, strict=True):
            assert isinstance(embedding, np.ndarray)
            assert embedding.dtype == np.float32
            _check_metadata(metadata)
        self._server.on_upsert(ids)
        for position, pk in enumerate(ids):
            stored = self.records.setdefault(pk, {"metadata": {}, "document": None})
            merged = {**stored["metadata"], **metadatas[position]}
            stored["metadata"] = {key: value for key, value in merged.items() if value is not None}
            stored["embedding"] = embeddings[position]
            if documents is not None:
                stored["document"] = documents[position]
        self._model.dimension = len(embeddings[0])

    def get(
        self,
        *,
        ids: list[str] | None = None,
        where: dict[str, Any] | None = None,
        limit: int | None = None,
        offset: int = 0,
        include: list[str],
    ) -> dict[str, Any]:
        """Return records in insertion order."""
        with self._server.request("get", limit):
            self._server.on_get()
        found = [pk for pk in self.records if ids is None or pk in ids]
        for key, condition in (where or {}).items():
            found = [pk for pk in found if self.records[pk]["metadata"].get(key) in condition["$in"]]
        found = found[offset:][:limit]
        return {
            "ids": found,
            "metadatas": [self.records[pk]["metadata"] for pk in found] if "metadatas" in include else None,
            "documents": [self.records[pk]["document"] for pk in found] if "documents" in include else None,
        }

    def delete(self, *, ids: list[str]) -> dict[str, int]:
        """Delete records by ID."""
        with self._server.request("delete", len(ids)):
            self._server.on_delete(ids)
        return {"deleted": sum(self.records.pop(pk, None) is not None for pk in ids)}

    def count(self) -> int:
        """Return the number of records."""
        return len(self.records)


class FakeSession:
    """The SDK's HTTP session."""

    def __init__(self) -> None:
        self.timeout: Any = None
        self.closed = False

    def close(self) -> None:
        """Record the close."""
        self.closed = True


class FakeSystem:
    """The SDK's internal component container."""


class FakeSharedSystemClient:
    """The SDK's registry of open systems."""

    _identifier_to_system: ClassVar[dict[str, Any]] = {}


class FakeClient:
    """The SDK client. Its constructor sends requests through the two methods that the adapter overrides."""

    server: ClassVar["FakeServer"]
    http_sessions: list[Any]  # set by the adapter's subclass

    def __init__(self, *, tenant: str | None, database: str | None, settings: Any) -> None:
        self.tenant, self.database, self.settings = tenant, database, settings
        self.closed = False
        self._backend = self.server
        self._system = FakeSystem()
        self._server = SimpleNamespace(_session=FakeSession())
        self._backend.clients.append(self)
        self._remember(self._system)
        self.get_user_identity()
        self._admin_client = SimpleNamespace(_system=FakeSystem(), _server=SimpleNamespace(_session=FakeSession()))
        self._remember(self._admin_client._system)
        self._validate_tenant_database(tenant=tenant or "from-key", database=database or "from-key")

    @staticmethod
    def _remember(system: FakeSystem) -> None:
        """Register a system. Like the SDK, nothing removes it again."""
        FakeSharedSystemClient._identifier_to_system[str(id(system))] = system

    def get_user_identity(self) -> None:
        """Send the first request of a connection."""
        self.identity_timeout = self._server._session.timeout
        with self._backend.request("connect", self.settings.chroma_server_host):
            self._backend.on_connect()

    def _validate_tenant_database(self, tenant: str, database: str) -> None:
        """Send the other requests of a connection."""
        self.admin_timeout = self._admin_client._server._session.timeout
        self._backend.on_validate()

    def get_max_batch_size(self) -> int:
        """Return the server limit."""
        self._backend.on_limits()
        reported = self._backend.reported_batch_size
        return self._backend.max_batch_size if reported is None else reported

    def get_collection(self, *, name: str, embedding_function: Any) -> FakeCollection:
        """Return a collection or raise."""
        assert embedding_function is None
        with self._backend.request("get_collection", name):
            self._backend.on_get()
        if name not in self._backend.collections:
            raise NotFoundError(f"Collection [{name}] does not exist")
        return self._backend.collections[name]

    def get_or_create_collection(
        self, *, name: str, configuration: dict[str, Any], embedding_function: Any
    ) -> FakeCollection:
        """Create a collection, or return the existing one and ignore the configuration."""
        assert embedding_function is None
        with self._backend.request("get_or_create_collection", configuration):
            return self._backend.add_collection(name=name, configuration=configuration)

    def list_collections(self, *, limit: int, offset: int) -> list[FakeCollection]:
        """Return one page of collections."""
        with self._backend.request("list_collections", offset):
            pass
        return list(self._backend.collections.values())[offset : offset + limit]

    def close(self) -> None:
        """Record the close."""
        self.closed = True


class FakeServer:
    """State shared by all clients, with hooks that inject failures."""

    def __init__(self) -> None:
        self.collections: dict[str, FakeCollection] = {}
        self.clients: list[FakeClient] = []
        self.calls: list[tuple[str, Any]] = []
        self.max_batch_size = 5461
        self.reported_batch_size: int | None = None  # None: report the real limit
        self.in_progress = 0
        self.most_in_progress = 0
        self.request_seconds = 0.0
        self.on_connect: Callable[[], None] = lambda: None
        self.on_validate: Callable[[], None] = lambda: None
        self.on_limits: Callable[[], None] = lambda: None
        self.on_upsert: Callable[[list[str]], None] = lambda ids: None
        self.on_get: Callable[[], None] = lambda: None
        self.on_delete: Callable[[list[str]], None] = lambda ids: None
        self._lock = threading.Lock()

    @contextmanager
    def request(self, name: str, detail: Any) -> Iterator[None]:
        """Remember a request, and how many ran at the same time."""
        with self._lock:
            self.calls.append((name, detail))
            self.in_progress += 1
            self.most_in_progress = max(self.most_in_progress, self.in_progress)
        try:
            if self.request_seconds:
                real_sleep(self.request_seconds)
            yield
        finally:
            with self._lock:
                self.in_progress -= 1

    def requests(self, name: str) -> list[Any]:
        """Return the details of every request with this name."""
        return [detail for call, detail in self.calls if call == name]

    def add_collection(self, *, name: str, configuration: dict[str, Any]) -> FakeCollection:
        """Create a collection unless it exists."""
        with self._lock:
            return self.collections.setdefault(
                name, FakeCollection(name=name, configuration=configuration, server=self)
            )


def build_modules(server: FakeServer) -> dict[str, ModuleType]:
    """Return the fake ``chromadb`` modules, connected to server."""
    FakeSharedSystemClient._identifier_to_system = {}
    client_class = type("Client", (FakeClient,), {"server": server})
    contents: dict[str, dict[str, Any]] = {
        "chromadb": {},
        "chromadb.api": {},
        "chromadb.api.client": {"Client": client_class},
        "chromadb.api.shared_system_client": {"SharedSystemClient": FakeSharedSystemClient},
        "chromadb.config": {
            "Settings": type("Settings", (SimpleNamespace,), {}),
            "DEFAULT_TENANT": "default_tenant",
            "DEFAULT_DATABASE": "default_database",
        },
        "chromadb.errors": {"ChromaError": ChromaError, "ChromaAuthError": ChromaAuthError},
    }
    modules: dict[str, ModuleType] = {}
    for name, members in contents.items():
        modules[name] = ModuleType(name)
        for member, value in members.items():
            setattr(modules[name], member, value)
    return modules
