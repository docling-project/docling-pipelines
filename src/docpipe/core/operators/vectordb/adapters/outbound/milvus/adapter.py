# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Milvus adapter for vector database operations.

This adapter implements the VectorStorePort interface for Milvus.
"""

from collections.abc import Callable
from typing import Any

import pyarrow as pa
from pydantic import BaseModel

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.operator_utils import resolve_env_var
from docpipe.core.operators.vectordb.adapters.outbound.factories.vector_store_factory import register_vector_store
from docpipe.core.operators.vectordb.adapters.outbound.milvus.batch_processor import MilvusBatchProcessor
from docpipe.core.operators.vectordb.adapters.outbound.milvus.client import MilvusClient
from docpipe.core.operators.vectordb.adapters.outbound.milvus.config import MilvusConfig
from docpipe.core.operators.vectordb.adapters.outbound.milvus.index_manager import (
    MilvusIndexManager,
    MilvusIndexTypes,
    MilvusVectorModes,
)
from docpipe.core.operators.vectordb.ports.outbound.vector_store import VectorStorePort
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.integrations.secrets.secret_value import reveal_value
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.operators.slack_reference import CHANNEL_ID_PATTERN, SLACK_TS_PATTERN
from docpipe.utils.operators.vectordb_utils import (
    detect_all_vector_dimensions,
    detect_vector_dimension,
    generate_composite_pk,
)

logger = get_logger(__name__)

# Milvus adapter default values
DEFAULT_INDEX_TYPE = "HNSW"
DEFAULT_METRIC_TYPE = "L2"


@register_vector_store
class MilvusAdapter(VectorStorePort):
    """Adapter for Milvus vector database.

    This adapter wraps the Milvus components and provides a unified
    interface for vector database operations. It delegates to:
    - MilvusClient: Connection management
    - MilvusIndexManager: Collection operations
    - MilvusBatchProcessor: Bulk operations

    The adapter pattern allows the VectorDBOperator to work with Milvus
    without being tightly coupled to Milvus-specific implementation details.

    Supports both standalone Milvus and wx.data deployments.
    """

    ADAPTER_NAME = "milvus"
    ADAPTER_DISPLAY_NAME = "Milvus"

    def __init__(self, **adapter_config: Any) -> None:
        """Initialize Milvus adapter.

        All parameters are extracted from adapter_config, which is the provider_config
        dict passed directly from VectorDBOperator.

        Args:
            **adapter_config: Configuration dictionary (from provider_config) containing:
                Resource configuration:
                - collection_name: Name of the collection (required)
                - vector_dimension: Dimension of vector embeddings
                - embeddings_column: Name of embeddings column
                - available_features: Feature configuration
                - feature_mappings: Column to field mappings

                Connection and provider-specific parameters:
                - host: Milvus server host (default: localhost)
                - port: Milvus server port (default: 19530)
                - uri: Full URI for connection (for wx.data or cloud deployments)
                - token: API token for authentication (for wx.data)
                - username: Username for authentication (optional)
                - password: Password for authentication (optional)
                - database: Database name (default: "default")
                - ssl: Use SSL/TLS connection (optional)
                - ssl_certificate: SSL certificate path (optional)
                - batch_size: Batch size for bulk operations (default: 100)
                - vector_mode: Vector indexing mode ('dense', 'sparse', 'binary', 'gpu')
                - index_type: Vector index algorithm (FLAT, IVF_FLAT, HNSW, GPU_CAGRA, etc.)
                - metric_type: Similarity metric (L2, IP, COSINE)
                - index_parameters: Index-specific parameters
                - add_sparse_vector: Legacy sparse mode flag (maps to vector_mode='sparse')
        """
        adapter_config = reveal_value(adapter_config)
        # collection_name is now part of provider_config — read it from config
        self.collection_name = adapter_config.get(OperatorConstants.VectorDB.COLLECTION_NAME)
        if not self.collection_name:
            raise ValueError("collection_name is required for the Milvus adapter")
        self.embeddings_column = adapter_config.get(
            OperatorConstants.Columns.EMBEDDINGS_COLUMN, OperatorConstants.Columns.EMBEDDINGS_COLUMN_DEFAULT
        )
        self.vector_dimension = adapter_config.get(
            OperatorConstants.VectorDB.VECTOR_DIMENSION, OperatorConstants.VectorDB.DEFAULT_VECTOR_DIMENSION
        )
        self.vector_mode = self._resolve_vector_mode(adapter_config)
        # Batch processor still takes the legacy boolean
        self.add_sparse_vector = self.vector_mode == MilvusVectorModes.SPARSE
        available_features = adapter_config.get(OperatorConstants.Config.AVAILABLE_FEATURES, {})
        feature_mappings: list[dict[str, str]] = adapter_config.get(OperatorConstants.Config.FEATURE_MAPPINGS, [])

        self.primary_key_field = OperatorConstants.VectorDB.DEFAULT_PRIMARY_KEY_FIELD

        # Extract connection parameters from provider_config in adapter_config
        # ${VAR} references resolve from the environment, as in the OpenSearch and Weaviate adapters.
        host = resolve_env_var(adapter_config.get(OperatorConstants.VectorDB.HOST, "localhost"))
        port = adapter_config.get(OperatorConstants.VectorDB.PORT, 19530)
        uri = resolve_env_var(adapter_config.get(OperatorConstants.VectorDB.URI))
        token = resolve_env_var(adapter_config.get(OperatorConstants.VectorDB.TOKEN))
        username = resolve_env_var(adapter_config.get(OperatorConstants.VectorDB.USERNAME))
        password = resolve_env_var(adapter_config.get(OperatorConstants.VectorDB.PASSWORD))
        database = resolve_env_var(adapter_config.get(OperatorConstants.VectorDB.DATABASE, "default"))
        auth_type = adapter_config.get(OperatorConstants.VectorDB.AUTH_TYPE)
        secure = adapter_config.get(OperatorConstants.VectorDB.SECURE, False)
        batch_size = adapter_config.get(OperatorConstants.Config.BATCH_SIZE, 100)
        is_lite: bool = auth_type == "lite"

        # Extract Milvus-specific parameters from provider_config in adapter_config.
        # Milvus Lite only supports FLAT, so an unset index_type resolves to FLAT there instead of the HNSW
        # default. An explicitly configured index_type is honored and validated as before.
        index_type = adapter_config.get(
            OperatorConstants.VectorDB.INDEX_TYPE, MilvusIndexTypes.FLAT if is_lite else DEFAULT_INDEX_TYPE
        )
        metric_type = adapter_config.get(OperatorConstants.VectorDB.METRIC_TYPE, DEFAULT_METRIC_TYPE)
        index_parameters = adapter_config.get(OperatorConstants.VectorDB.INDEX_PARAMETERS, {})

        # Validate the index configuration before connecting so flow validation reports
        # misconfiguration (e.g. GPU + COSINE) even when Milvus is unreachable.
        MilvusIndexManager.validate_index_config(
            vector_mode=self.vector_mode,
            index_type=index_type,
            metric_type=metric_type,
            index_parameters=index_parameters,
            is_lite=is_lite,
        )

        # Note: Sparse vector mode uses hardcoded index configuration in MilvusIndexManager
        # The index_type and metric_type parameters here are only used for dense vectors
        if self.add_sparse_vector:
            logger.info("Sparse vector mode enabled: using hardcoded SPARSE_INVERTED_INDEX with BM25")

        # Initialize Milvus client
        self.client_manager = MilvusClient(
            host=host,
            port=port,
            uri=uri,
            token=token,
            username=username,
            password=password,
            database=database,
            auth_type=auth_type,
            secure=secure,
        )

        # Get the Milvus client
        client = self.client_manager.get_client()
        self.client = client

        # Initialize index manager
        self.index_manager = MilvusIndexManager(
            client=client,
            collection_name=self.collection_name or "",
            index_type=index_type,
            metric_type=metric_type,
            index_parameters=index_parameters,
            available_features=available_features,
            feature_mappings=feature_mappings,
            primary_key_field=self.primary_key_field,
            auto_id=False,
            vector_mode=self.vector_mode,
            is_lite=is_lite,
        )

        # Initialize batch processor
        self.batch_processor = MilvusBatchProcessor(
            client=client,
            collection_name=self.collection_name or "",
            batch_size=batch_size,
            available_features=available_features,
            feature_mappings=feature_mappings,
            primary_key_field=self.primary_key_field,
            embeddings_column=self.embeddings_column,
            add_sparse_vector=self.add_sparse_vector,
        )

        logger.info(
            "Initialized MilvusAdapter for collection: %s (vector_mode: %s, index: %s, metric: %s, lite: %s)",
            self.collection_name,
            self.vector_mode,
            index_type,
            metric_type,
            is_lite,
        )

    @staticmethod
    def _resolve_vector_mode(config: dict[str, Any]) -> str:
        """Resolve vector_mode from config with backward compatibility for add_sparse_vector.

        Resolution order:
        1. Explicit 'vector_mode' (rejected when 'add_sparse_vector' is true and the mode is not 'sparse')
        2. 'add_sparse_vector': True -> 'sparse'
        3. Inferred from 'index_type' (BIN_* -> 'binary', GPU_* -> 'gpu', otherwise 'dense')

        Raises:
            DocpipeException: 'add_sparse_vector' is true together with a 'vector_mode' other than 'sparse'.
        """
        vector_mode = config.get(OperatorConstants.VectorDB.VECTOR_MODE)
        add_sparse_vector = config.get(
            OperatorConstants.VectorDB.ADD_SPARSE_VECTOR, OperatorConstants.VectorDB.ADD_SPARSE_VECTOR_DEFAULT
        )
        if vector_mode is not None:
            if add_sparse_vector and vector_mode != MilvusVectorModes.SPARSE:
                raise DocpipeException(
                    message=(
                        f"MilvusDB Error: add_sparse_vector=true conflicts with vector_mode='{vector_mode}'. "
                        "Set vector_mode to 'sparse' or remove add_sparse_vector."
                    ),
                    status_code=400,
                    error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
                )
            return str(vector_mode)
        if add_sparse_vector:
            return MilvusVectorModes.SPARSE
        return MilvusVectorModes.infer_from_index_type(index_type=config.get(OperatorConstants.VectorDB.INDEX_TYPE))

    def close(self) -> None:
        """Close the underlying Milvus client connection and release any file locks."""
        self.client_manager.close()

    @staticmethod
    def get_config_schema() -> type[BaseModel]:
        """Return the Pydantic config model class for this adapter."""
        return MilvusConfig

    def index_documents(self, documents: list[tuple[str, dict[str, Any]]]) -> tuple[int, list[dict[str, Any]]]:
        """Index documents in Milvus.

        Args:
            documents: List of (doc_id, document_dict) tuples to index

        Returns:
            Tuple of (success_count, failed_items)
        """
        # Create batches; rows that cannot be stored are rejected here instead of failing their batch
        batches, rejected_items = self.batch_processor.create_batches(documents=documents)

        # Process batches
        success_count, insert_failed_items = self.batch_processor.process_batches(batches=batches)
        failed_items: list[dict[str, Any]] = rejected_items + insert_failed_items

        logger.debug("Indexed %s documents in %s batches, %s failed", success_count, len(batches), len(failed_items))

        return success_count, failed_items

    def query_by_doc_names(self, doc_names: list[str], fields: list[str] | None = None) -> list[dict[str, Any]]:
        """Query documents by their names.

        Args:
            doc_names: List of document names to query
            fields: Optional list of fields to return

        Returns:
            List of matching documents
        """
        return self.batch_processor.query_by_doc_names(doc_names=doc_names, fields=fields)

    def delete_documents_by_ids(self, doc_ids: list[str]) -> tuple[int, int]:
        """Delete documents by their IDs.

        Args:
            doc_ids: List of document IDs to delete

        Returns:
            Tuple of (success_count, failed_count)
        """
        return self.batch_processor.delete_documents_by_ids(doc_ids=doc_ids)

    @staticmethod
    def _validate_predicate_values(*, predicates: list[dict[str, Any]]) -> None:
        """Validate predicate values before constructing Milvus filter expressions."""
        for predicate in predicates:
            for field_name, value in predicate.items():
                if value is None:
                    raise ValueError(f"Purge predicate value for '{field_name}' cannot be None")
                str_val = str(value)
                if "\x00" in str_val:
                    raise ValueError(f"Purge predicate value for '{field_name}' cannot contain null bytes")
                if field_name == "channel_id":
                    if not CHANNEL_ID_PATTERN.match(str_val):
                        raise ValueError(f"Invalid channel_id in purge predicate: '{str_val}'")
                elif field_name == "message_ts":
                    if not SLACK_TS_PATTERN.match(str_val):
                        raise ValueError(f"Invalid message_ts in purge predicate: '{str_val}'")

    @staticmethod
    def _build_purge_filter(*, predicates: list[dict[str, Any]], field_resolver: Callable[[str], str]) -> str:
        """Build a safely escaped Milvus boolean filter expression from validated predicates."""
        predicate_exprs: list[str] = []
        for predicate in predicates:
            field_exprs: list[str] = []
            for field_name, value in predicate.items():
                mapped_field = field_resolver(field_name)
                escaped_val = (
                    str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
                )
                field_exprs.append(f'{mapped_field} == "{escaped_val}"')
            if field_exprs:
                predicate_exprs.append(f"({' and '.join(field_exprs)})")
        return " or ".join(predicate_exprs)

    def purge_by_predicates(self, *, predicates: list[dict[str, Any]]) -> int:
        """Purge rows matching the given list of predicates.

        Args:
            predicates: List of predicate dictionaries where each key-value pair must match.

        Returns:
            Number of rows removed (or 0 when the collection does not exist or no rows match).

        Raises:
            ValueError: If a predicate value is None, contains null bytes, or fails identifier
                validation (e.g. malformed ``channel_id`` or ``message_ts``).
            DocpipeException: If a predicate field is missing from the collection schema (400)
                or if Milvus connection, describe, load, or delete operations fail (500).
        """
        if not predicates:
            return 0

        # Step 1: Validate predicate values before any network or collection checks
        self._validate_predicate_values(predicates=predicates)

        # Step 2: Check existence using client.has_collection directly so connection errors propagate
        try:
            exists = self.client.has_collection(collection_name=self.collection_name)
        except Exception as e:
            raise DocpipeException(
                message=f"MilvusDB Error: Connection failure while checking collection '{self.collection_name}': {e}",
                status_code=500,
                error_code=ErrorCode.OPERATOR_EXECUTION_FAILED,
            ) from e

        if not exists:
            logger.info("Collection '%s' does not exist; purge returned 0 rows", self.collection_name)
            return 0

        # Step 3: Schema validation of predicate fields
        try:
            # pymilvus stub return type for describe_collection is narrower than dict[str, Any]
            desc: dict[str, Any] = self.client.describe_collection(collection_name=self.collection_name)  # type: ignore[assignment]
            stored_fields = {f.get("name") for f in desc.get("fields", []) if f.get("name")}
        except Exception as e:
            raise DocpipeException(
                message=f"MilvusDB Error: Failed to describe collection '{self.collection_name}': {e}",
                status_code=500,
                error_code=ErrorCode.OPERATOR_EXECUTION_FAILED,
            ) from e

        for predicate in predicates:
            for field_name in predicate:
                mapped_field = self.index_manager.resolve_field_name(feature_name=field_name)
                if mapped_field not in stored_fields:
                    raise DocpipeException(
                        message=(
                            f"MilvusDB Error: Purge predicate field '{field_name}' (mapped to '{mapped_field}') "
                            f"does not exist in collection '{self.collection_name}'"
                        ),
                        status_code=400,
                        error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
                    )

        # Step 4: Load collection
        try:
            self.client.load_collection(collection_name=self.collection_name)
        except Exception as e:
            raise DocpipeException(
                message=f"MilvusDB Error: Failed to load collection '{self.collection_name}': {e}",
                status_code=500,
                error_code=ErrorCode.OPERATOR_EXECUTION_FAILED,
            ) from e

        # Step 5: Build filter expressions with escaping
        combined_filter = self._build_purge_filter(
            predicates=predicates,
            field_resolver=lambda fname: self.index_manager.resolve_field_name(feature_name=fname),
        )
        if not combined_filter:
            return 0

        # Step 6: Execute delete
        try:
            res = self.client.delete(collection_name=self.collection_name, filter=combined_filter)
            if isinstance(res, dict):
                return int(res.get("delete_count", 0))
            if isinstance(res, list):
                return len(res)
            if isinstance(res, int):
                return res
            if hasattr(res, "delete_count"):
                return int(res.delete_count)
            return 0
        except Exception as e:
            raise DocpipeException(
                message=f"MilvusDB Error: Failed to purge by predicates from collection '{self.collection_name}': {e}",
                status_code=500,
                error_code=ErrorCode.OPERATOR_EXECUTION_FAILED,
            ) from e

    def get_document_count(self) -> int:
        """Get total document count in the collection.

        Returns:
            Number of documents in the collection
        """
        return self.batch_processor.get_document_count()

    def create_index(self, *, dimension_mapping: dict[str, int]) -> None:
        """Create the Milvus collection if it doesn't exist.

        Args:
            dimension_mapping: Dictionary mapping vector column names to their dimensions
        """
        # Pass the full dimension_mapping to create_collection for multi-model support
        self.index_manager.create_collection(dimension_mapping=dimension_mapping)
        logger.info("Created collection: %s with dimension mapping: %s", self.collection_name, dimension_mapping)

    def refresh_index(self) -> None:
        """Refresh the collection to make recent changes visible.

        Note: Milvus automatically flushes data, but we can explicitly flush if needed.
        """
        try:
            # Milvus client flush is handled automatically, but we can call it explicitly
            # The MilvusClient doesn't expose a direct flush method in the simplified API
            # Data is automatically persisted
            logger.debug("Collection '%s' data is automatically persisted", self.collection_name)
        except Exception as e:
            logger.warning("Error during collection refresh: %s", e)

    def validate_existing_schema(self, *, dimension_mapping: dict[str, int]) -> None:
        """Validate existing Milvus collection schema against runtime vector dimensions."""
        self.index_manager.validate_existing_collection(dimension_mapping=dimension_mapping)

    def validate_vector_feature_types(self, *, feature_types: dict[str, str | None]) -> None:
        """Validate the index configuration against upstream vector feature types."""
        self.index_manager.validate_vector_feature_types(feature_types=feature_types)

    def index_exists(self) -> bool:
        """Check if the Milvus collection already exists.

        Returns:
            True if collection exists, False otherwise
        """
        return self.index_manager.collection_exists()

    def detect_vector_dimension(self, *, table: pa.Table, column_name: str | None = None) -> int | None:
        """Detect vector dimension from embeddings data.

        Args:
            table: PyArrow table containing embeddings
            column_name: Name of the embeddings column to detect dimension for

        Returns:
            Detected dimension or None if detection fails
        """
        col_name = column_name if column_name is not None else self.embeddings_column
        return detect_vector_dimension(table=table, embeddings_column=col_name)

    def detect_all_vector_dimensions(self, table: pa.Table, *, vector_columns: list[str]) -> dict[str, int]:
        """Detect dimensions for all specified vector columns.

        Supports multi-model embeddings by detecting dimensions for all vector columns.

        Args:
            table: PyArrow table containing embeddings
            vector_columns: List of vector column names to detect dimensions for

        Returns:
            Dictionary mapping column names to their dimensions
        """
        return detect_all_vector_dimensions(table=table, vector_columns=vector_columns)

    def get_chunk_ids_for_documents(self, doc_ids: list[str]) -> dict[str, set[str]]:
        """Return all existing chunk PKs grouped by doc ID.

        Args:
            doc_ids: List of doc_id_hash values to look up.

        Returns:
            Mapping of doc_id -> set of chunk PKs.
        """
        return self.batch_processor.get_chunk_ids_for_documents(doc_ids=doc_ids)

    def generate_chunk_pk(self, *, file_id: str, chunk_index: int, chunk_content: str) -> str:
        """Generate a content-hash composite primary key for this chunk.

        Older versions of Milvus do not support native upsert, so modified records
        must be deleted and re-inserted. By tying the PK to chunk content, any change
        to a chunk's text produces a new PK, which causes the stale record to be deleted
        during the cleanup pass and a fresh record to be inserted — effectively an upsert
        without requiring server-side upsert support.

        Args:
            file_id: The file identifier.
            chunk_index: Zero-based position of the chunk (unused by this strategy).
            chunk_content: The text content of the chunk.

        Returns:
            Composite PK string in the format ``{file_hash}_{content_hash}``.
        """
        return generate_composite_pk(file_id=file_id, chunk_content=chunk_content)
