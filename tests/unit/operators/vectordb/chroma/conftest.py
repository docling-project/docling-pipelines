# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Fixtures for the Chroma adapter tests."""

import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import pytest

from docpipe.core.operators.vectordb.adapters.outbound.factories.vector_store_factory import VectorStoreFactory

from .fakes import FakeServer, build_modules

_PACKAGE = "docpipe.core.operators.vectordb.adapters.outbound.chroma"
# These import the SDK, directly or through each other, so they are re-imported against the fake one.
_SDK_MODULES = ("client", "client_pool", "index_manager", "batch_processor", "adapter")

FEATURES: dict[str, Any] = {
    "doc_id_hash": {"type": "string", "is_primary": True, "available_for_vector_db": True},
    "id": {"type": "string"},
    "name": {"type": "string"},
    "content": {"type": "string", "available_for_vector_db": True},
    "embeddings": {"type": "vector", "available_for_vector_db": True},
}
MAPPINGS: list[dict[str, str]] = [
    {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
    {"feature_name": "id", "mapped_column_name": "document_id"},
    {"feature_name": "name", "mapped_column_name": "document_name"},
    {"feature_name": "embeddings", "mapped_column_name": "dense_embeddings"},
]


@dataclass
class Store:
    """The storage engine as the adapter wires it."""

    lease: Any
    manager: Any
    processor: Any

    def prepare(self, *, dimension: int = 3) -> "Store":
        """Create the collection and expect vectors of this dimension."""
        self.manager.create_collection(dimension=dimension)
        self.processor.dimension = dimension
        return self

    def write(self, documents: list[tuple[str, dict[str, Any]]]) -> tuple[int, list[dict[str, Any]]]:
        """Index documents."""
        result: tuple[int, list[dict[str, Any]]] = self.processor.index_documents(documents=documents)
        return result


def _forget_sdk_modules() -> None:
    """Drop the adapter modules that hold a reference to an SDK."""
    package = sys.modules.get(_PACKAGE)
    for name in _SDK_MODULES:
        sys.modules.pop(f"{_PACKAGE}.{name}", None)
        if package is not None and hasattr(package, name):
            delattr(package, name)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeServer]:
    """Install the fake SDK for one test and return its server."""
    fake = FakeServer()
    for name, module in build_modules(fake).items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    eager, lazy = dict(VectorStoreFactory._adapters), dict(VectorStoreFactory._lazy_adapters)
    _forget_sdk_modules()
    # A test elsewhere may have loaded the adapter against another SDK, and the factory keeps that class.
    VectorStoreFactory._adapters.pop("chroma", None)
    VectorStoreFactory.register_lazy("chroma", f"{_PACKAGE}.adapter", "ChromaAdapter")
    yield fake
    _forget_sdk_modules()
    VectorStoreFactory._adapters, VectorStoreFactory._lazy_adapters = eager, lazy


@pytest.fixture
def no_sdk(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every import of the SDK fail, as without the ``chroma`` extra."""
    for name in build_modules(server):
        monkeypatch.setitem(sys.modules, name, None)


@pytest.fixture
def make_store(server: FakeServer) -> Iterator[Callable[..., Store]]:
    """Return a factory for connected storage engines."""
    from docpipe.core.operators.vectordb.adapters.outbound.chroma.batch_processor import ChromaBatchProcessor
    from docpipe.core.operators.vectordb.adapters.outbound.chroma.client_pool import ChromaClientPool
    from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import ChromaConfig
    from docpipe.core.operators.vectordb.adapters.outbound.chroma.index_manager import ChromaIndexManager

    pool = ChromaClientPool()

    def build(*, features: Any = None, mappings: Any = None, **values: Any) -> Store:
        config = ChromaConfig.model_validate(
            {
                "collection_name": "docs",
                "available_features": FEATURES if features is None else features,
                "feature_mappings": MAPPINGS if mappings is None else mappings,
                **values,
            }
        )
        lease = pool.acquire(config=config)
        manager = ChromaIndexManager(lease=lease, config=config)
        return Store(
            lease=lease,
            manager=manager,
            processor=ChromaBatchProcessor(lease=lease, index_manager=manager, config=config),
        )

    yield build
    pool.close_all()


@pytest.fixture
def ready_store(make_store: Callable[..., Store]) -> Store:
    """Return a storage engine whose collection exists and expects 3 dimensions."""
    return make_store().prepare()


def chunks(*, file_id: str = "a.pdf", count: int = 3, **row: Any) -> list[tuple[str, dict[str, Any]]]:
    """Return chunks in the shape the operator passes."""
    from docpipe.core.operators.vectordb.adapters.outbound.chroma.batch_processor import chunk_pk

    return [
        (
            chunk_pk(file_id=file_id, chunk_index=index),
            {"id": file_id, "name": file_id, "content": f"text {index}", "embeddings": [0.1, 0.2, 0.3], **row},
        )
        for index in range(count)
    ]
