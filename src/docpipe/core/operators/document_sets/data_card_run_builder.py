# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builds the data card run record of a ``document_set`` node from its configuration and table.

The builder is pure: it performs no I/O and reads no repository. Input is the operator
configuration (which carries the compiled flow definition), the stored table, and the start
time of the run. Output is a ``DataCardRunRecord`` that ``DataCardService`` merges into the card.

Nothing is copied wholesale from a node configuration. Every recorded value is read through a
closed allowlist of named keys (see ``_LOCATION_RULES``), so a credential key that is added to
an operator later cannot reach the card. A value that is a ``vault://`` reference is skipped,
and a ``${VAR}`` placeholder is recorded as written because environment variables are never
resolved here.
"""

import heapq
import re
from collections import deque
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import urlsplit

import pyarrow as pa
import pyarrow.compute as pc

from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardRunRecord
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCardChunkDetails,
    DataCardDerivativeStore,
    DataCardEmbedding,
    DataCardEntityTable,
    DataCardFeatureMapping,
    DataCardOperator,
    DataCardRun,
    DataCardSource,
)
from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.storage.entity_store_operator import DEFAULT_ENTITY_SCHEMA, EntityStoreOperator
from docpipe.core.operators.vectordb import VectorStoreFactory
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.integrations.secrets.secret_provider import is_vault_reference
from docpipe.utils.operators.vectordb_utils import detect_vector_dimension, is_valid_connection_label


class DataCardRunBuilder:
    """Static helpers that turn one ``document_set`` execution into a ``DataCardRunRecord``."""

    UNKNOWN_FLOW_NAME = "unknown-flow"
    UNKNOWN_LANGUAGE = "UNKNOWN"
    CHUNK_TYPE_KEY = "chunk_type"
    EMBEDDING_TYPE_DENSE = "dense"
    EMBEDDING_TYPE_BINARY = "binary"
    VECTOR_MODE_SPARSE = "sparse"
    DIMENSION_SAMPLE_ROWS = 10

    _BINARY_QUANTIZATIONS = frozenset(("binary", "ubinary"))
    _FILESYSTEM_PROVIDERS = frozenset(("filesystem", "local", "file"))
    _WEB_PROVIDERS = frozenset(("web",))
    _SLACK_PROVIDERS = frozenset(("slack",))

    _URL_AUTHORITY: ClassVar[re.Pattern[str]] = re.compile(
        r"(?P<scheme>[A-Za-z][A-Za-z0-9+.-]*)://(?P<authority>[^/]*)(?P<path>/.*)?", re.DOTALL
    )
    _PORT_SUFFIX: ClassVar[re.Pattern[str]] = re.compile(r":(?:\d+|\$\{[^}]*\})$")

    # provider -> (keys tried in order for the display name, keys whose present values become the paths)
    _LOCATION_RULES: ClassVar[dict[str, tuple[tuple[str, ...], tuple[str, ...]]]] = {
        "s3": (("bucket",), ("prefix",)),
        "ibm_cos": (("bucket",), ("prefix",)),
        "sharepoint": (("drive_id", "document_library_id"), ("folder_path", "file_path")),
        "onedrive": (("drive_id", "document_library_id"), ("folder_path", "file_path")),
        "dropbox": ((), ("folder_path", "file_path")),
        "google_drive": (("drive_id",), ("folder_path", "folder_id", "file_id")),
        "box": ((), ("folder_id", "file_id")),
        "box_driver": ((), ("folder_id", "file_id")),
    }

    @staticmethod
    def build(*, config: dict[str, Any], table: pa.Table, start_time: int | float | None) -> DataCardRunRecord:
        """Build the run record of one ``document_set`` execution.

        Args:
            config: Operator configuration. Holds ``flow_definition``, ``id`` (or ``node_id``),
                ``job_id``, ``job_run_id`` and optionally ``flow_id``. The ``flow_id`` is read from
                this config only. The flow definition is not a source, because the authoring
                compiler mints a random ``flow_id`` for a flow that has none, so a flow without a
                stored identity is keyed by its name instead.
            table: The table the node received and stored.
            start_time: Run start as epoch seconds, or None or a non-positive value when unknown.

        Returns:
            The record. The operators list is empty when the flow definition, its DAG, or the
            node is missing, and ``language`` and ``propagate_source_acls`` are None when they
            cannot be derived.
        """
        flow_definition = config.get(DocpipeConstants.FLOW_DEFINITION)
        definition = flow_definition if isinstance(flow_definition, dict) else {}
        nodes = DataCardRunBuilder._dag_nodes(flow_definition=definition)

        flow_name = DataCardRunBuilder._flow_name(flow_definition=definition)
        flow_id = DataCardRunBuilder._text(value=config.get(DocpipeConstants.FLOW_ID)) or flow_name

        self_id = DataCardRunBuilder._text(value=config.get(OperatorConstants.Columns.ID)) or DataCardRunBuilder._text(
            value=config.get(DocpipeConstants.NODE_ID)
        )
        selected, ancestor_ids = DataCardRunBuilder._select_nodes(nodes=nodes, self_id=self_id)

        has_lang_detect = any(
            node.get(OperatorConstants.Misc.OPERATOR) == OperatorConstants.Operators.LANG_DETECT
            for node in selected
            if node[OperatorConstants.Columns.ID] in ancestor_ids
        )
        run = DataCardRun(
            id=DataCardRunBuilder._text(value=config.get(DocpipeConstants.JOB_RUN_ID)) or "",
            operators=[DataCardRunBuilder._operator_entry(node=node, table=table) for node in selected],
        )
        run.executed_at, run.duration = DataCardRunBuilder._run_timing(start_time=start_time)

        return DataCardRunRecord(
            flow_id=flow_id,
            flow_name=flow_name,
            job_id=DataCardRunBuilder._text(value=config.get(DocpipeConstants.JOB_ID)) or "",
            run=run,
            documents_received=table.num_rows,
            documents_stored=table.num_rows,
            language=DataCardRunBuilder._derive_language(table=table, has_lang_detect=has_lang_detect),
            propagate_source_acls=DataCardRunBuilder._derive_acl_flag(nodes=nodes, flow_definition=definition),
        )

    @staticmethod
    def flow_has_acl_operator(*, config: dict[str, Any]) -> bool:
        """Return True when the flow definition in ``config`` contains an ``acl_operator`` node.

        Used to decide whether the ACL flag must be raised before rows are written. False when the
        definition or its DAG is missing, because nothing can then be derived.

        Args:
            config: Operator configuration holding ``flow_definition``.
        """
        flow_definition = config.get(DocpipeConstants.FLOW_DEFINITION)
        definition = flow_definition if isinstance(flow_definition, dict) else {}
        return bool(
            DataCardRunBuilder._derive_acl_flag(
                nodes=DataCardRunBuilder._dag_nodes(flow_definition=definition), flow_definition=definition
            )
        )

    @staticmethod
    def _text(*, value: Any) -> str | None:
        """Return the value when it is a non-blank string that is not a ``vault://`` reference."""
        if isinstance(value, str) and value.strip() and not is_vault_reference(value):
            return value
        return None

    @staticmethod
    def _text_list(*, value: Any) -> list[str]:
        """Return the usable strings of a list value, or an empty list when the value is not a list."""
        if not isinstance(value, list):
            return []
        return [item for item in (DataCardRunBuilder._text(value=entry) for entry in value) if item is not None]

    @staticmethod
    def _name(*, value: Any) -> str | None:
        """Return a usable string lower-cased and stripped, as provider names are compared."""
        text = DataCardRunBuilder._text(value=value)
        return text.strip().lower() if text is not None else None

    @staticmethod
    def _dict(*, value: Any) -> dict[str, Any]:
        """Return the value when it is a dictionary, otherwise an empty dictionary."""
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _flow_name(*, flow_definition: dict[str, Any]) -> str:
        """Return the flow name from ``name``, falling back to ``flow_name`` and then ``unknown-flow``."""
        return (
            DataCardRunBuilder._text(value=flow_definition.get(DocpipeConstants.NAME))
            or DataCardRunBuilder._text(value=flow_definition.get(DocpipeConstants.FLOW_NAME))
            or DataCardRunBuilder.UNKNOWN_FLOW_NAME
        )

    @staticmethod
    def _dag_nodes(*, flow_definition: dict[str, Any]) -> list[dict[str, Any]]:
        """Return the DAG nodes that have a string ``id``, in definition order, first node winning a duplicate ID."""
        dag = flow_definition.get(DocpipeConstants.DAG)
        if not isinstance(dag, list):
            return []
        nodes: list[dict[str, Any]] = []
        seen: set[str] = set()
        for node in dag:
            node_id = node.get(OperatorConstants.Columns.ID) if isinstance(node, dict) else None
            if isinstance(node_id, str) and node_id and node_id not in seen:
                seen.add(node_id)
                nodes.append(node)
        return nodes

    @staticmethod
    def _parent_ids(*, node: dict[str, Any]) -> list[str]:
        """Return the distinct IDs of the nodes feeding ``node``, in edge order."""
        edges = node.get(DocpipeConstants.INPUT_EDGES)
        if not isinstance(edges, list):
            return []
        parents: list[str] = []
        for edge in edges:
            ref = edge.get(DocpipeConstants.NODE_ID_REF) if isinstance(edge, dict) else None
            if isinstance(ref, str) and ref and ref not in parents:
                parents.append(ref)
        return parents

    @staticmethod
    def _select_nodes(*, nodes: list[dict[str, Any]], self_id: str | None) -> tuple[list[dict[str, Any]], set[str]]:
        """Pick the nodes a run lists, upstream to downstream.

        Kept are every ancestor of the node (breadth-first over the input edges, each node once) and
        every ``vectordb`` descendant of it, with the ``embeddings`` nodes on the way, because a store
        without its embedding cannot be searched, and every ``entity_store`` descendant. The node itself is not kept. The kept nodes are ordered
        by one topological sort (Kahn) over the whole definition, ties broken by definition order.

        Args:
            nodes: DAG nodes in definition order.
            self_id: ID of the ``document_set`` node, or None when unknown.

        Returns:
            The ordered kept nodes and the IDs of the ancestors among them. Both are empty when the
            node is not in the definition.
        """
        by_id = {node[OperatorConstants.Columns.ID]: node for node in nodes}
        if self_id is None or self_id not in by_id:
            return [], set()

        parents = {
            node_id: [ref for ref in DataCardRunBuilder._parent_ids(node=node) if ref in by_id]
            for node_id, node in by_id.items()
        }
        children: dict[str, list[str]] = {node_id: [] for node_id in by_id}
        for node_id, refs in parents.items():
            for ref in refs:
                children[ref].append(node_id)

        ancestors = DataCardRunBuilder._reach(start=self_id, edges=parents)
        descendants = DataCardRunBuilder._reach(start=self_id, edges=children)
        sinks = {
            node_id
            for node_id in descendants
            if by_id[node_id].get(OperatorConstants.Misc.OPERATOR) == OperatorConstants.Operators.VECTORDB
        }
        entity_stores = {
            node_id
            for node_id in descendants
            if by_id[node_id].get(OperatorConstants.Misc.OPERATOR) == OperatorConstants.Operators.ENTITY_STORE_OPERATOR
        }
        embeddings = {
            node_id
            for node_id in descendants
            if by_id[node_id].get(OperatorConstants.Misc.OPERATOR) == OperatorConstants.Operators.EMBEDDINGS
            and sinks & DataCardRunBuilder._reach(start=node_id, edges=children)
        }
        kept = (ancestors | sinks | embeddings | entity_stores) - {self_id}

        index = {node[OperatorConstants.Columns.ID]: position for position, node in enumerate(nodes)}
        indegree = {node_id: len(refs) for node_id, refs in parents.items()}
        ready = [index[node_id] for node_id, degree in indegree.items() if degree == 0]
        heapq.heapify(ready)
        order: list[str] = []
        while ready:
            node_id = nodes[heapq.heappop(ready)][OperatorConstants.Columns.ID]
            order.append(node_id)
            for child in children[node_id]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    heapq.heappush(ready, index[child])
        placed = set(order)
        order.extend(
            node[OperatorConstants.Columns.ID] for node in nodes if node[OperatorConstants.Columns.ID] not in placed
        )

        selected = [by_id[node_id] for node_id in order if node_id in kept]
        return selected, ancestors - {self_id}

    @staticmethod
    def _reach(*, start: str, edges: dict[str, list[str]]) -> set[str]:
        """Return every node reachable from ``start`` over ``edges`` (breadth-first, each node once)."""
        visited = {start}
        queue = deque([start])
        while queue:
            for neighbour in edges.get(queue.popleft(), []):
                if neighbour not in visited:
                    visited.add(neighbour)
                    queue.append(neighbour)
        visited.discard(start)
        return visited

    @staticmethod
    def _operator_entry(*, node: dict[str, Any], table: pa.Table) -> DataCardOperator:
        """Build the entry of one node, with the details recorded for its operator type."""
        operator_type = DataCardRunBuilder._text(value=node.get(OperatorConstants.Misc.OPERATOR))
        node_config = DataCardRunBuilder._dict(value=node.get(OperatorConstants.Config.CONFIG))
        entry = DataCardOperator(
            type=operator_type,
            node_id=DataCardRunBuilder._text(value=node.get(OperatorConstants.Columns.ID)),
            name=DataCardRunBuilder._text(value=node.get(OperatorConstants.Columns.NAME)),
        )
        if operator_type == OperatorConstants.Operators.INGEST_SOURCE:
            entry.sources = [DataCardRunBuilder._build_source(node_config=node_config)]
        elif operator_type == OperatorConstants.Operators.CHUNKER:
            entry.chunk_details = DataCardRunBuilder._build_chunk_details(node_config=node_config)
        elif operator_type == OperatorConstants.Operators.EMBEDDINGS:
            entry.embeddings = [DataCardRunBuilder._build_embedding(node_config=node_config, table=table)]
        elif operator_type == OperatorConstants.Operators.VECTORDB:
            entry.derivative_store = DataCardRunBuilder._build_derivative_store(node_config=node_config)
        elif operator_type == OperatorConstants.Operators.ENTITY_STORE_OPERATOR:
            entry.derivative_store = DataCardRunBuilder._build_entity_store(node_config=node_config, table=table)
        return entry

    @staticmethod
    def _build_source(*, node_config: dict[str, Any]) -> DataCardSource:
        """Build the source of an ingest node from the location keys of its provider only."""
        provider = DataCardRunBuilder._name(value=node_config.get(OperatorConstants.Config.PROVIDER))
        source = DataCardSource(input=provider)
        if provider is None:
            return source
        provider_config = DataCardRunBuilder._dict(value=node_config.get(OperatorConstants.Config.PROVIDER_CONFIG))

        if provider in DataCardRunBuilder._FILESYSTEM_PROVIDERS:
            source.paths = DataCardRunBuilder._text_list(value=provider_config.get(OperatorConstants.Misc.PATHS))
            source.name = source.paths[0] if source.paths else None
        elif provider in DataCardRunBuilder._WEB_PROVIDERS:
            source.name, source.paths = DataCardRunBuilder._web_location(urls=provider_config.get("urls"))
        elif provider in DataCardRunBuilder._SLACK_PROVIDERS:
            source.paths = DataCardRunBuilder._text_list(value=provider_config.get("channel_names")) or (
                DataCardRunBuilder._text_list(value=provider_config.get("channel_ids"))
            )
        elif provider in DataCardRunBuilder._LOCATION_RULES:
            name_keys, path_keys = DataCardRunBuilder._LOCATION_RULES[provider]
            for key in name_keys:
                source.name = DataCardRunBuilder._text(value=provider_config.get(key))
                if source.name is not None:
                    break
            source.paths = [
                value
                for value in (DataCardRunBuilder._location_value(value=provider_config.get(key)) for key in path_keys)
                if value is not None
            ]
        return source

    @staticmethod
    def _location_value(*, value: Any) -> str | None:
        """Return a location value as written, or reduced when it is an ``http(s)`` URL.

        A share link can carry a signed query string or user information, and any viewer can read the card.
        """
        text = DataCardRunBuilder._text(value=value)
        if text is not None and re.match(r"https?://", text.strip(), flags=re.IGNORECASE):
            return DataCardRunBuilder._reduce_url(url=text)[0]
        return text

    @staticmethod
    def _web_location(*, urls: Any) -> tuple[str | None, list[str]]:
        """Return the host of the first usable URL and every URL reduced to scheme, host, port and path."""
        name: str | None = None
        paths: list[str] = []
        for url in DataCardRunBuilder._text_list(value=urls):
            reduced, host = DataCardRunBuilder._reduce_url(url=url)
            if reduced is None:
                continue
            if name is None:
                name = host
            paths.append(reduced)
        return name, paths

    @staticmethod
    def _reduce_url(*, url: str) -> tuple[str | None, str | None]:
        """Reduce a URL to scheme, host, port and path, dropping user information, query and fragment.

        A ``${VAR}`` placeholder in the host or port is kept as written, because the standard parser would
        lower-case it or reject it. A URL that is only a ``${VAR}`` placeholder without a scheme is kept as
        written (minus query and fragment). Anything else that does not parse to a scheme and host is skipped.

        Returns:
            The reduced URL and its host, or ``(None, None)`` when the URL is skipped.
        """
        bare = re.split(r"[?#]", url, maxsplit=1)[0].strip()
        authority = DataCardRunBuilder._URL_AUTHORITY.match(bare)
        if authority is not None and "${" in authority["authority"]:
            return DataCardRunBuilder._reduce_placeholder_url(match=authority)
        try:
            parts = urlsplit(bare)
            host = parts.hostname
            port = parts.port
        except ValueError:
            return None, None
        if parts.scheme and host:
            netloc = f"[{host}]" if ":" in host else host
            if port is not None:
                netloc = f"{netloc}:{port}"
            return f"{parts.scheme}://{netloc}{parts.path}", host
        if "${" in bare and "@" not in bare:
            return bare, None
        return None, None

    @staticmethod
    def _reduce_placeholder_url(*, match: re.Match[str]) -> tuple[str | None, str | None]:
        """Reduce a URL whose host or port holds a ``${VAR}`` placeholder, keeping the placeholder's case."""
        netloc = match["authority"].rsplit("@", 1)[-1]
        if not netloc:
            return None, None
        host = DataCardRunBuilder._PORT_SUFFIX.sub("", netloc)
        return f"{match['scheme'].lower()}://{netloc}{match['path'] or ''}", host

    @staticmethod
    def _build_chunk_details(*, node_config: dict[str, Any]) -> DataCardChunkDetails:
        """Build the chunk details from the configured chunk type and size."""
        size = node_config.get(OperatorConstants.Processing.CHUNK_SIZE)
        return DataCardChunkDetails(
            type=DataCardRunBuilder._text(value=node_config.get(DataCardRunBuilder.CHUNK_TYPE_KEY)),
            size=size if isinstance(size, int) and not isinstance(size, bool) else None,
        )

    @staticmethod
    def _build_embedding(*, node_config: dict[str, Any], table: pa.Table) -> DataCardEmbedding:
        """Build the embedding entry: provider, model, source column, type and the dimension seen in the table."""
        if node_config.get(OperatorConstants.Config.PROVIDER) is None:
            provider: str | None = OperatorConstants.Config.PROVIDER_LITELLM
        else:
            provider = DataCardRunBuilder._name(value=node_config.get(OperatorConstants.Config.PROVIDER))
        provider_config = DataCardRunBuilder._dict(value=node_config.get(OperatorConstants.Config.PROVIDER_CONFIG))
        column = (
            DataCardRunBuilder._text(value=node_config.get(OperatorConstants.Columns.EMBEDDINGS_COLUMN))
            or OperatorConstants.Columns.EMBEDDINGS_COLUMN_DEFAULT
        )
        return DataCardEmbedding(
            type=DataCardRunBuilder._embedding_type(node_config=node_config, table=table, column=column),
            provider=provider,
            model_id=DataCardRunBuilder._text(value=provider_config.get(OperatorConstants.Config.MODEL_ID)),
            feature=column,
            dimension_size=detect_vector_dimension(table=table, embeddings_column=column),
        )

    @staticmethod
    def _embedding_type(*, node_config: dict[str, Any], table: pa.Table, column: str) -> str:
        """Return ``binary`` when the node quantizes to bits or the stored vectors are raw bytes, else ``dense``."""
        quantization = node_config.get(OperatorConstants.Config.QUANTIZATION)
        if isinstance(quantization, str) and quantization.lower() in DataCardRunBuilder._BINARY_QUANTIZATIONS:
            return DataCardRunBuilder.EMBEDDING_TYPE_BINARY
        if column in table.column_names:
            values = table[column]
            for position in range(min(table.num_rows, DataCardRunBuilder.DIMENSION_SAMPLE_ROWS)):
                value = values[position].as_py()
                if value is None or (isinstance(value, (list, bytes, bytearray)) and not value):
                    continue
                if isinstance(value, (bytes, bytearray)) or (
                    isinstance(value, list) and value and isinstance(value[0], (bytes, bytearray))
                ):
                    return DataCardRunBuilder.EMBEDDING_TYPE_BINARY
                break
        return DataCardRunBuilder.EMBEDDING_TYPE_DENSE

    @staticmethod
    def _build_entity_store(*, node_config: dict[str, Any], table: pa.Table) -> DataCardDerivativeStore:
        """Build the derivative store of an ``entity_store`` node from the documents that the set received."""
        backend = (
            DataCardRunBuilder._name(value=node_config.get(OperatorConstants.Storage.DATA_BACKEND))
            or OperatorConstants.Storage.DEFAULT_DATA_BACKEND
        )
        schema = ""
        if backend == OperatorConstants.Storage.BACKEND_POSTGRES:
            schema = f"{node_config.get(OperatorConstants.Storage.SCHEMA, DEFAULT_ENTITY_SCHEMA)}."
        names = EntityStoreOperator.table_names(config=node_config, table=table)
        return DataCardDerivativeStore(
            name=backend, entities=[DataCardEntityTable(name=name, path=f"{schema}{name}") for name in names]
        )

    @staticmethod
    def _build_derivative_store(*, node_config: dict[str, Any]) -> DataCardDerivativeStore | None:
        """Build the derivative store of a ``vectordb`` node. No host, URI, port or credential is read.

        Returns None when the node sets an explicit ``connection`` that is not a usable label. Retrieval reads
        a missing connection as ``default``, so recording null for a typo would route it to the wrong cluster.
        """
        provider_config = DataCardRunBuilder._dict(value=node_config.get(OperatorConstants.Config.PROVIDER_CONFIG))
        connection = node_config.get(OperatorConstants.VectorDB.CONNECTION)
        if connection is not None and not is_valid_connection_label(connection):
            return None
        if OperatorConstants.Config.PROVIDER in node_config:
            provider = DataCardRunBuilder._name(value=node_config[OperatorConstants.Config.PROVIDER])
        else:
            provider = OperatorConstants.VectorDB.OPENSEARCH
        return DataCardDerivativeStore(
            name=provider,
            path=DataCardRunBuilder._text(value=provider_config.get(OperatorConstants.VectorDB.INDEX_NAME))
            or DataCardRunBuilder._text(value=provider_config.get(OperatorConstants.VectorDB.COLLECTION_NAME)),
            connection=connection,
            add_sparse_vector=DataCardRunBuilder._sparse_mode(
                node_config=node_config, provider_config=provider_config, provider=provider
            ),
            similarity=DataCardRunBuilder._similarity(provider_config=provider_config, provider=provider),
            feature_mappings=DataCardRunBuilder._feature_mappings(
                value=node_config.get(OperatorConstants.Config.FEATURE_MAPPINGS)
            ),
        )

    @staticmethod
    def _sparse_mode(*, node_config: dict[str, Any], provider_config: dict[str, Any], provider: str | None) -> bool:
        """Mirror the operator: explicit Milvus ``vector_mode`` first, else the node key, else ``provider_config``."""
        vector_mode = provider_config.get(OperatorConstants.VectorDB.VECTOR_MODE)
        if vector_mode is not None and provider == OperatorConstants.VectorDB.MILVUS:
            return vector_mode == DataCardRunBuilder.VECTOR_MODE_SPARSE
        key = OperatorConstants.VectorDB.ADD_SPARSE_VECTOR
        if isinstance(node_config.get(key), bool):
            return bool(node_config[key])
        if isinstance(provider_config.get(key), bool):
            return bool(provider_config[key])
        return False

    @staticmethod
    def _similarity(*, provider_config: dict[str, Any], provider: str | None) -> str | None:
        """Return the similarity the node asks for, or None when the provider is unknown or cannot be loaded."""
        try:
            adapter = VectorStoreFactory.get_adapter_class(provider or "")
        except DocpipeException:
            return None
        return adapter.configured_similarity(settings=provider_config)

    @staticmethod
    def _feature_mappings(*, value: Any) -> list[DataCardFeatureMapping] | None:
        """Return the mappings as written, keeping items with two usable string fields, or None.

        None means the node set no usable mapping, so a consumer applies the operator defaults.
        The defaults are never computed here, because they depend on features seen at run time.
        """
        if not isinstance(value, list):
            return None
        mappings: list[DataCardFeatureMapping] = []
        for item in value:
            if not isinstance(item, dict):
                continue
            feature = DataCardRunBuilder._text(value=item.get(OperatorConstants.Misc.FEATURE_NAME))
            column = DataCardRunBuilder._text(value=item.get(OperatorConstants.Misc.MAPPED_COLUMN_NAME))
            if feature is not None and column is not None:
                mappings.append(DataCardFeatureMapping(feature_name=feature, mapped_column_name=column))
        return mappings or None

    @staticmethod
    def _run_timing(*, start_time: int | float | None) -> tuple[str, int]:
        """Return ``executed_at`` (RFC 3339 UTC) and ``duration`` in whole seconds.

        The start time is used when it is a positive number, otherwise the recording time.
        """
        now = datetime.now(UTC)
        started = now
        if isinstance(start_time, (int, float)) and not isinstance(start_time, bool) and start_time > 0:
            try:
                started = datetime.fromtimestamp(start_time, tz=UTC)
            except (OverflowError, OSError, ValueError):
                started = now
        return started.strftime("%Y-%m-%dT%H:%M:%SZ"), max(0, int((now - started).total_seconds()))

    @staticmethod
    def _derive_language(*, table: pa.Table, has_lang_detect: bool) -> str | None:
        """Return the most frequent ``lang_name`` other than ``UNKNOWN`` when a ``lang_detect`` node is upstream."""
        column = OperatorConstants.Columns.LANGUAGE_NAME_COLUMN_KEY
        if not has_lang_detect or column not in table.column_names:
            return None
        best: tuple[int, str] | None = None
        for item in pc.value_counts(table[column]).to_pylist():
            value, count = item["values"], item["counts"]
            if not isinstance(value, str) or not value or value == DataCardRunBuilder.UNKNOWN_LANGUAGE:
                continue
            if best is None or (-count, value) < (-best[0], best[1]):
                best = (count, value)
        return best[1] if best else None

    @staticmethod
    def _derive_acl_flag(*, nodes: list[dict[str, Any]], flow_definition: dict[str, Any]) -> bool | None:
        """Return True when any node of the definition is an ``acl_operator``, False otherwise.

        None when the definition has no DAG or no usable node, so the card stays unknown instead of recording
        "not protected".
        """
        if not isinstance(flow_definition.get(DocpipeConstants.DAG), list) or not nodes:
            return None
        return any(
            node.get(OperatorConstants.Misc.OPERATOR) == OperatorConstants.Operators.ACL_OPERATOR for node in nodes
        )
