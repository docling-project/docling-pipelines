# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Real-server tests for the SingleStore VectorDB provider.

The suite runs against a SingleStore server and is meant for manual, pre-release use; it is not wired into CI and
has not been run by the author of the provider (the SingleStore dev image needs a license key). The server comes
from, in order:

1. ``DOCPIPE_TEST_SINGLESTORE_HOST`` with optional ``..._PORT``, ``..._USER``, ``..._PASSWORD``, ``..._SSL_MODE``;
2. a server already listening on ``localhost:3306`` that accepts ``DOCPIPE_TEST_SINGLESTORE_PASSWORD``;
3. ``deployments/docker/docker-compose.singlestore.yml`` started with ``docker compose`` (needs
   ``SINGLESTORE_LICENSE`` and ``SINGLESTORE_ROOT_PASSWORD`` in the environment) and stopped afterwards.

The suite creates and drops its own database. Tests that need a server that is not available are skipped with a
"BLOCKED" reason; a skip is not a pass.
"""

import contextlib
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pytest
import singlestoredb

from docpipe.core.constants.constants import ExecutionStatus, Metrics
from docpipe.core.operators.vectordb import VectorDBOperator
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.client import SingleStoreClient
from docpipe.core.operators.vectordb.metadata_fetcher import VectorDBMetadataFetcher

COMPOSE_FILE = Path(__file__).resolve().parents[3] / "deployments" / "docker" / "docker-compose.singlestore.yml"
COMPOSE_PROJECT = "docpipe-singlestore-test"
READY_TIMEOUT_SECONDS = 180

DENSE_DIM = 8
ALT_DIM = 4


# ---------------------------------------------------------------------------
# Server management
# ---------------------------------------------------------------------------


class Endpoint:
    """Connection details of a SingleStore server."""

    def __init__(self, *, host: str, port: int, user: str, password: str, ssl_mode: str) -> None:
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.ssl_mode = ssl_mode

    def provider_config(self, **overrides: Any) -> dict[str, Any]:
        return {
            "host": self.host,
            "port": self.port,
            "user": self.user,
            "password": self.password,
            "ssl_mode": self.ssl_mode,
            **overrides,
        }

    def connect(self, *, database: str | None = None) -> Any:
        options = SingleStoreClient.build_ssl_options(ssl_mode=self.ssl_mode, ssl_ca=None)
        return singlestoredb.connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            database=database,
            autocommit=True,
            connect_timeout=5,
            **options,
        )


def _is_ready(endpoint: Endpoint) -> bool:
    try:
        connection = endpoint.connect()
    except Exception:
        return False
    connection.close()
    return True


def _wait_until_ready(endpoint: Endpoint) -> bool:
    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if _is_ready(endpoint):
            return True
        time.sleep(3)
    return False


def _compose_command() -> list[str] | None:
    """Return the available compose invocation, preferring the plugin."""
    if shutil.which("docker"):
        probe = subprocess.run(["docker", "compose", "version"], capture_output=True, check=False)
        if probe.returncode == 0:
            return ["docker", "compose"]
    if shutil.which("docker-compose"):
        return ["docker-compose"]
    return None


def _compose(args: list[str]) -> None:
    command = _compose_command()
    if command is None:
        raise RuntimeError("neither 'docker compose' nor 'docker-compose' is available")
    subprocess.run(
        [*command, "-p", COMPOSE_PROJECT, "-f", str(COMPOSE_FILE), *args],
        check=True,
        capture_output=True,
        timeout=300,
    )


@pytest.fixture(scope="session")
def server() -> Iterator[Endpoint]:
    """Yield a ready endpoint from the environment, a running server, or compose; skip as blocked otherwise."""
    endpoint = Endpoint(
        host=os.getenv("DOCPIPE_TEST_SINGLESTORE_HOST", "localhost"),
        port=int(os.getenv("DOCPIPE_TEST_SINGLESTORE_PORT", "3306")),
        user=os.getenv("DOCPIPE_TEST_SINGLESTORE_USER", "root"),
        password=os.getenv("DOCPIPE_TEST_SINGLESTORE_PASSWORD", os.getenv("SINGLESTORE_ROOT_PASSWORD", "")),
        ssl_mode=os.getenv("DOCPIPE_TEST_SINGLESTORE_SSL_MODE", "require"),
    )
    if not endpoint.password:
        pytest.skip("BLOCKED: set DOCPIPE_TEST_SINGLESTORE_PASSWORD (a password is required with TLS)")
    if _is_ready(endpoint):
        yield endpoint
        return
    if os.getenv("DOCPIPE_TEST_SINGLESTORE_HOST"):
        pytest.skip("BLOCKED: SingleStore configured by DOCPIPE_TEST_SINGLESTORE_HOST is not ready")
    if _compose_command() is None or not COMPOSE_FILE.exists():
        pytest.skip("BLOCKED: no reachable SingleStore server and no docker compose available to start one")
    if not os.getenv("SINGLESTORE_LICENSE"):
        pytest.skip("BLOCKED: SINGLESTORE_LICENSE is required to start the SingleStore dev image")
    os.environ.setdefault("SINGLESTORE_ROOT_PASSWORD", endpoint.password)
    try:
        _compose(["up", "-d", "singlestore"])
    except (subprocess.SubprocessError, RuntimeError) as exc:
        pytest.skip(f"BLOCKED: could not start SingleStore with docker compose: {exc}")
    try:
        if not _wait_until_ready(endpoint):
            pytest.skip("BLOCKED: SingleStore started by docker compose did not become ready")
        yield endpoint
    finally:
        with contextlib.suppress(Exception):
            _compose(["down", "-v"])


@pytest.fixture(scope="session")
def database(server: Endpoint) -> Iterator[str]:
    """Create a database for the whole suite and drop it afterwards."""
    name = f"docpipe_it_{uuid.uuid4().hex[:10]}"
    connection = server.connect()
    cursor = connection.cursor()
    cursor.execute(f"CREATE DATABASE `{name}`")
    try:
        yield name
    finally:
        with contextlib.suppress(Exception):
            cursor.execute(f"DROP DATABASE IF EXISTS `{name}`")
        connection.close()


@pytest.fixture
def table_name() -> str:
    return f"chunks_{uuid.uuid4().hex[:10]}"


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

EMBEDDING_COLUMNS: dict[str, tuple[str, int]] = {
    "embeddings": ("vector_embeddings", DENSE_DIM),
    "embeddings_alt": ("vector_embeddings_alt", ALT_DIM),
}


def vectordb_config(
    *,
    server: Endpoint,
    database: str,
    table: str,
    embeddings: tuple[str, ...] = ("embeddings",),
    sparse: bool = False,
    provider_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a fresh ``vectordb`` operator config for a SingleStore table."""
    features: dict[str, dict[str, Any]] = {
        "doc_id_hash": {
            "type": "string",
            "available_for_vector_db": True,
            "mandatory_for_vector_db": True,
            "is_primary": True,
        },
        "content": {"type": "string", "available_for_vector_db": True},
        "name": {"type": "string", "available_for_vector_db": True},
    }
    mappings = [
        {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
        {"feature_name": "content", "mapped_column_name": "text"},
        {"feature_name": "name", "mapped_column_name": "document_name"},
    ]
    for column in embeddings:
        features[column] = {"type": "vector", "available_for_vector_db": True, "mandatory_for_vector_db": True}
        mappings.append({"feature_name": column, "mapped_column_name": EMBEDDING_COLUMNS[column][0]})
    return {
        "provider": "singlestore",
        "doc_id_column": "doc_id_hash",
        "add_sparse_vector": sparse,
        "provider_config": server.provider_config(database=database, table_name=table, **(provider_overrides or {})),
        "available_features": features,
        "feature_mappings": mappings,
    }


def make_table(
    *,
    docs: list[dict[str, Any]],
    embeddings: tuple[str, ...] = ("embeddings",),
    dims: dict[str, int] | None = None,
) -> pa.Table:
    """Build an in-memory chunked table.

    Each doc is ``{"hash": str, "name": str, "chunks": list[str]}``.
    """
    rng = np.random.default_rng(7)
    columns: dict[str, Any] = {
        "doc_id_hash": [d["hash"] for d in docs],
        "name": [d.get("name", d["hash"]) for d in docs],
        "content": [" ".join(d["chunks"]) for d in docs],
        "chunked_content": [[{"chunk": text} for text in d["chunks"]] for d in docs],
    }
    for column in embeddings:
        dim = (dims or {}).get(column, EMBEDDING_COLUMNS[column][1])
        columns[column] = [rng.random((len(d["chunks"]), dim)).tolist() for d in docs]
    return pa.table(columns)


def doc(*, hash_: str, chunks: int, prefix: str | None = None) -> dict[str, Any]:
    label = prefix or hash_
    return {"hash": hash_, "name": f"{hash_}.txt", "chunks": [f"{label} chunk {i}" for i in range(chunks)]}


def run(*, config: dict[str, Any], table: pa.Table) -> dict[str, Any]:
    """Run the operator once and return its metadata."""
    _, metadata = VectorDBOperator(config).transform(table)
    return metadata


def failed_ids(metadata: dict[str, Any]) -> list[str]:
    return [entry["id"] for entry in metadata[Metrics.External.FAILED_DOCS]]


@pytest.fixture
def query(server: Endpoint, database: str) -> Iterator[Callable[[str], list[tuple[Any, ...]]]]:
    """Return a function that runs a read-only SQL statement against the suite database."""
    connection = server.connect(database=database)

    def _query(sql: str) -> list[tuple[Any, ...]]:
        cursor = connection.cursor()
        cursor.execute(sql)
        return list(cursor.fetchall())

    yield _query
    connection.close()


def count(query: Callable[[str], list[tuple[Any, ...]]], table: str) -> int:
    return int(query(f"SELECT COUNT(*) FROM `{table}`")[0][0])


# ---------------------------------------------------------------------------
# Writing and re-ingesting
# ---------------------------------------------------------------------------


def test_new_table_is_created_and_chunks_are_written(
    server: Endpoint, database: str, table_name: str, query: Callable[[str], list[tuple[Any, ...]]]
) -> None:
    table = make_table(docs=[doc(hash_="d1", chunks=3), doc(hash_="d2", chunks=3)])

    metadata = run(config=vectordb_config(server=server, database=database, table=table_name), table=table)

    assert metadata[Metrics.External.PROCESSED_DOCS] == 2
    assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0
    assert count(query, table_name) == 6
    column_types = {row[0]: str(row[1]).lower() for row in query(f"DESCRIBE `{table_name}`")}
    assert column_types["vector_embeddings"].startswith(f"vector({DENSE_DIM}")
    assert "VECTOR INDEX" in str(query(f"SHOW CREATE TABLE `{table_name}`")[0][1]).upper()


def test_reingest_updates_text_in_place(
    server: Endpoint, database: str, table_name: str, query: Callable[[str], list[tuple[Any, ...]]]
) -> None:
    config = lambda: vectordb_config(server=server, database=database, table=table_name)  # noqa: E731
    run(config=config(), table=make_table(docs=[doc(hash_="d1", chunks=3, prefix="old")]))
    before = sorted(row[0] for row in query(f"SELECT pk FROM `{table_name}`"))

    run(config=config(), table=make_table(docs=[doc(hash_="d1", chunks=3, prefix="new")]))

    after = sorted(row[0] for row in query(f"SELECT pk FROM `{table_name}`"))
    assert after == before
    assert all(row[0].startswith("new") for row in query(f"SELECT text FROM `{table_name}`"))


def test_reingest_with_fewer_chunks_deletes_the_tail(
    server: Endpoint, database: str, table_name: str, query: Callable[[str], list[tuple[Any, ...]]]
) -> None:
    config = lambda: vectordb_config(server=server, database=database, table=table_name)  # noqa: E731
    run(config=config(), table=make_table(docs=[doc(hash_="d1", chunks=5)]))

    run(config=config(), table=make_table(docs=[doc(hash_="d1", chunks=2)]))

    assert count(query, table_name) == 2


def test_reingesting_one_file_leaves_other_files_untouched(
    server: Endpoint, database: str, table_name: str, query: Callable[[str], list[tuple[Any, ...]]]
) -> None:
    config = lambda: vectordb_config(server=server, database=database, table=table_name)  # noqa: E731
    run(config=config(), table=make_table(docs=[doc(hash_="d1", chunks=3), doc(hash_="d2", chunks=3)]))

    run(config=config(), table=make_table(docs=[doc(hash_="d1", chunks=1)]))

    assert count(query, table_name) == 4


def test_two_dense_columns_create_two_vector_columns(
    server: Endpoint, database: str, table_name: str, query: Callable[[str], list[tuple[Any, ...]]]
) -> None:
    columns = ("embeddings", "embeddings_alt")
    table = make_table(docs=[doc(hash_="d1", chunks=2)], embeddings=columns)

    metadata = run(
        config=vectordb_config(server=server, database=database, table=table_name, embeddings=columns), table=table
    )

    assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0
    column_types = {row[0]: str(row[1]).lower() for row in query(f"DESCRIBE `{table_name}`")}
    assert column_types["vector_embeddings"].startswith(f"vector({DENSE_DIM}")
    assert column_types["vector_embeddings_alt"].startswith(f"vector({ALT_DIM}")


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def test_dimension_mismatch_fails_before_any_write(
    server: Endpoint, database: str, table_name: str, query: Callable[[str], list[tuple[Any, ...]]]
) -> None:
    config = lambda: vectordb_config(server=server, database=database, table=table_name)  # noqa: E731
    run(config=config(), table=make_table(docs=[doc(hash_="d1", chunks=2)]))

    metadata = run(
        config=config(),
        table=make_table(docs=[doc(hash_="d2", chunks=2)], dims={"embeddings": ALT_DIM}),
    )

    assert metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.FAILED.value
    assert failed_ids(metadata) == ["d2"]
    assert "dimension mismatch" in metadata[Metrics.External.FAILED_DOCS][0]["reason"].lower()
    assert count(query, table_name) == 2


def test_distance_metric_mismatch_with_existing_index_fails(
    server: Endpoint, database: str, table_name: str, query: Callable[[str], list[tuple[Any, ...]]]
) -> None:
    run(
        config=vectordb_config(server=server, database=database, table=table_name),
        table=make_table(docs=[doc(hash_="d1", chunks=2)]),
    )

    metadata = run(
        config=vectordb_config(
            server=server,
            database=database,
            table=table_name,
            provider_overrides={"distance_metric": "euclidean_distance"},
        ),
        table=make_table(docs=[doc(hash_="d2", chunks=2)]),
    )

    assert metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.FAILED.value
    assert count(query, table_name) == 2


# ---------------------------------------------------------------------------
# Full-text search
# ---------------------------------------------------------------------------


def test_full_text_index_answers_match_queries(
    server: Endpoint, database: str, table_name: str, query: Callable[[str], list[tuple[Any, ...]]]
) -> None:
    table = make_table(docs=[doc(hash_="d1", chunks=2, prefix="alpha"), doc(hash_="d2", chunks=2, prefix="bravo")])

    metadata = run(config=vectordb_config(server=server, database=database, table=table_name, sparse=True), table=table)

    assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0
    rows = query(f"SELECT pk FROM `{table_name}` WHERE MATCH (TABLE `{table_name}`) AGAINST ('text:alpha')")
    assert len(rows) == 2


# ---------------------------------------------------------------------------
# Flow enrichment
# ---------------------------------------------------------------------------


def _enrichment(*, config: dict[str, Any]) -> dict[str, Any]:
    return VectorDBMetadataFetcher().fetch_metadata(
        adapter_name="singlestore",
        operator_config=config,
        available_features=config["available_features"],
    )


def test_enrichment_describes_an_existing_table(server: Endpoint, database: str, table_name: str) -> None:
    config = vectordb_config(server=server, database=database, table=table_name)
    run(config=config, table=make_table(docs=[doc(hash_="d1", chunks=2)]))

    result = _enrichment(config=config)

    assert table_name in result["available_resources"]
    assert result["selected_resource_schema"]["vector_embeddings"]["dimension"] == DENSE_DIM
    assert result["is_docpipe_supported_resource"]["supported"] is True
    assert result["stored_resource_metadata"]["vector_similarity"] == "DOT_PRODUCT"


def test_enrichment_for_a_table_that_does_not_exist_reports_no_error(
    server: Endpoint, database: str, table_name: str
) -> None:
    result = _enrichment(config=vectordb_config(server=server, database=database, table=table_name))

    assert result["selected_resource_schema"] == {}
    assert "error" not in result["is_docpipe_supported_resource"]


def test_enrichment_for_an_unreachable_server_reports_a_redacted_error(server: Endpoint, database: str) -> None:
    secret = "wrong-password-value"  # pragma: allowlist secret
    config = vectordb_config(
        server=server,
        database=database,
        table="whatever",
        provider_overrides={"password": secret},
    )

    result = _enrichment(config=config)

    supported = result["is_docpipe_supported_resource"]
    assert supported["supported"] is False
    assert supported["error"]
    assert secret not in supported["error"]
