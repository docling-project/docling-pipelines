# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""
Generic Vector Database Operator
"""

from typing import Any, ClassVar

import pyarrow as pa
from pydantic import ValidationError

from docpipe.core.constants.constants import AttributeDataTypes, DocpipeConstants, ExecutionStatus, Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.event_streaming.models import InputEvent
from docpipe.core.operators.abstract_operator import AbstractOperator, OperatorCategory
from docpipe.core.operators.operator_utils import OperatorUtils
from docpipe.core.operators.vectordb.adapters.outbound.factories.vector_store_factory import VectorStoreFactory
from docpipe.core.operators.vectordb.ports.outbound.vector_store import VectorStorePort
from docpipe.exceptions.docpipe_exceptions import DocpipeException, FlowExecutionFailedException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.core.memmap_file_utils import (
    read_embedding_metadata,
    yield_chunks_from_file,
    yield_embeddings_from_memmap_file,
)
from docpipe.utils.infrastructure.exception_sanitizer import format_pydantic_errors, sanitize_exception
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.operators.config_validation import validate_config_from_metadata
from docpipe.utils.operators.slack_reference import SlackReferenceParser
from docpipe.utils.operators.vectordb_utils import is_dense_or_binary_vector_feature

logger = get_logger()

# Register adapters lazily to avoid importing optional dependencies
# OpenSearch adapter (always available - no optional dependencies)
try:
    from docpipe.core.operators.vectordb.adapters.outbound.opensearch.adapter import OpenSearchAdapter  # noqa: F401

    logger.debug("OpenSearch adapter registered (eager)")
except ImportError as e:
    logger.warning("Failed to register OpenSearch adapter: %s", e)

# Milvus adapter (lazy - requires pymilvus)
VectorStoreFactory.register_lazy(
    "milvus", "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter", "MilvusAdapter"
)
logger.debug("Milvus adapter registered (lazy)")

# Weaviate adapter (lazy - requires weaviate-client)
VectorStoreFactory.register_lazy(
    "weaviate", "docpipe.core.operators.vectordb.adapters.outbound.weaviate.adapter", "WeaviateAdapter"
)
logger.debug("Weaviate adapter registered (lazy)")

# Constants
ENGINE_KEY: str = "engine"
ALGORITHM_KEY: str = "algorithm"
SPACE_TYPE_KEY: str = "space_type"
PROVIDER_DEFAULT: str = "opensearch"
ENGINE_PARAMETERS_KEY: str = "engine_parameters"
SCHEMA_TEMPLATE_PATH_KEY: str = "schema_template_path"
DEFAULT_BATCH_SIZE: int = 100
DEFAULT_VECTOR_DIMENSION: int = 384
NUMBER_OF_BATCHES_KEY: str = "number_of_batches"
LEGACY_CREATE_INDEX_KEY: str = "create_index"  # removed option; still detected to warn on legacy flows


class VectorDBOperator(AbstractOperator):  # type: ignore[misc]
    """
    Generic vector database operator using hexagonal architecture.

    This operator works with any vector database through the VectorStorePort interface.
    It delegates to provider-specific adapters (OpenSearch, Milvus, Weaviate).
    without being tightly coupled to any specific implementation.

    Supported Vector Databases:
    - opensearch: OpenSearch with multiple KNN engines (faiss, lucene, nmslib)
    - milvus: Milvus / Milvus Lite
    - weaviate: Weaviate with named vectors and BM25 sparse retrieval

    To add a new vector database:
    1. Create an adapter class implementing VectorStorePort
    2. Register it using @register_vector_store decorator
    3. The provider will be automatically available
    """

    short_name: str = OperatorConstants.Operators.VECTORDB
    category: OperatorCategory = OperatorCategory.VectorDB
    owner = DocpipeConstants.OWNER_DOCPIPE
    produces_output_features = False  # terminal operator: exposes no features downstream
    _VALID_OPERATIONS: ClassVar[frozenset[str]] = frozenset({"write", "delete"})

    def __init__(self, config: dict[str, Any]) -> None:
        """
        Initialize the Vector Database operator with configuration.

        Args:
            config: Configuration dictionary containing:
                - provider: Type of vector database ("opensearch", etc.)
                - Provider-specific configuration parameters
        """
        super().__init__(config)

        # Get vector database type and operation mode
        self.provider: str = config.get(OperatorConstants.Config.PROVIDER, PROVIDER_DEFAULT)
        self.operation: str = str(config.get("operation", "write") or "write").strip().lower()
        self.reference_scheme: str | None = config.get("reference_scheme")
        self.input_event: InputEvent | None = None
        raw_input_event = config.get("input_event")
        if raw_input_event is not None:
            self.input_event = InputEvent.model_validate(raw_input_event)

        # Extract common configuration
        self.doc_id_column: str = config.get(
            OperatorConstants.Columns.DOC_ID_COLUMN, OperatorConstants.Columns.DOC_ID_HASH_DEFAULT
        )
        if LEGACY_CREATE_INDEX_KEY in config:
            logger.warning(
                "The 'create_index' configuration parameter is deprecated and will be ignored. "
                "Index lifecycle is now handled automatically.",
                extra=self.common_log_arguments,
            )
        self.add_sparse_vector: bool = config.get(
            OperatorConstants.VectorDB.ADD_SPARSE_VECTOR, OperatorConstants.VectorDB.ADD_SPARSE_VECTOR_DEFAULT
        )

        # Initialize adapter using factory
        try:
            # provider_config carries all provider-specific parameters including the
            # resource name. Each adapter is responsible for validating its own required keys.
            adapter_config = self.config.get(OperatorConstants.Config.PROVIDER_CONFIG, {})

            # Validate that provider_config is not empty
            if not adapter_config:
                raise DocpipeException(
                    message=(
                        f"'provider_config' is required but missing or empty for provider '{self.provider}'. "
                        f"Connection parameters and the resource name must be supplied inside 'provider_config'."
                    ),
                    status_code=400,
                    error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
                )

            available_features = self.config.get(OperatorConstants.Config.AVAILABLE_FEATURES, {})
            adapter_config[OperatorConstants.Config.AVAILABLE_FEATURES] = available_features

            # Use user-provided feature_mappings when present; otherwise compute defaults
            # from available_features so _meta.feature_mappings is never stored as [].
            user_mappings: list[dict[str, str]] = self.config.get(OperatorConstants.Config.FEATURE_MAPPINGS, [])
            if not user_mappings and available_features:
                from docpipe.core.operators.vectordb.metadata_fetcher import compute_default_feature_mappings

                user_mappings = compute_default_feature_mappings(
                    available_features,
                    add_sparse_vector=self.add_sparse_vector,
                    content_column=self.doc_column,
                )
                logger.debug(
                    "No feature_mappings provided - computed defaults from available_features for provider '%s'",
                    self.provider,
                )
            # Store canonical list-of-dicts back into config so validation sees one shape
            self.config[OperatorConstants.Config.FEATURE_MAPPINGS] = user_mappings
            adapter_config[OperatorConstants.Config.FEATURE_MAPPINGS] = user_mappings
            # Add sparse vector configuration if present (providers with server-side BM25 sparse retrieval)
            if OperatorConstants.VectorDB.ADD_SPARSE_VECTOR in self.config:
                adapter_config[OperatorConstants.VectorDB.ADD_SPARSE_VECTOR] = self.config[
                    OperatorConstants.VectorDB.ADD_SPARSE_VECTOR
                ]

            # Pass schema_template_path if provided (operator-level config)
            schema_template_path = self.config.get(SCHEMA_TEMPLATE_PATH_KEY)
            if schema_template_path:
                adapter_config[SCHEMA_TEMPLATE_PATH_KEY] = schema_template_path

            if self.validating_flow:
                adapter_config[DocpipeConstants.VALIDATING_FLOW] = self.validating_flow

            self.adapter: VectorStorePort
            self._schema_cls = VectorStoreFactory.get_adapter_class(self.provider).get_config_schema()
            # While a flow is validated, a reference is replaced by a stand-in. The adapter
            # connects when it is built, so it is not built then (the attribute stays unset and
            # validate() reads only the config schema); no server sees the stand-in.
            if not self._holds_validation_sentinel(config=config):
                self.adapter = VectorStoreFactory.create(self.provider, **adapter_config)
        except DocpipeException as e:
            # Keep the adapter's own status/error code and do not wrap it again. A client library's text can
            # sit in its message (a connection failure quotes the URI), so it is sanitized; an exception whose
            # message is already safe is re-raised as it is.
            safe_message = sanitize_exception(exc=e, config_key=f"{self.short_name}.provider_config")
            if safe_message == str(e):
                raise
            raise DocpipeException(
                message=safe_message,
                status_code=e.status_code,
                error_code=e.error_code,
                message_code=e.message_code,
                more_info=e.more_info,
            ) from e
        except Exception as e:
            safe_error = sanitize_exception(exc=e, config_key=f"{self.short_name}.provider_config")
            raise DocpipeException(
                message=f"Failed to initialize vector database adapter '{self.provider}': {safe_error}",
                status_code=500,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            ) from e

        logger.info(
            "Initialized VectorDBOperator with adapter: %s",
            self.provider,
            extra=self.common_log_arguments,
        )

    @staticmethod
    def _holds_validation_sentinel(*, config: dict[str, Any]) -> bool:
        """Return True while a flow is validated and a provider setting is the reference stand-in."""
        if not config.get(DocpipeConstants.VALIDATING_FLOW):
            return False
        provider_config = config.get(OperatorConstants.Config.PROVIDER_CONFIG, {})
        return DocpipeConstants.VALIDATION_SECRET_SENTINEL in provider_config.values()

    def validate(self, errors: list[str], warnings: list[str], available_features: list[str]) -> None:
        """
        Validate operator configuration.

        When the operator was built for flow validation, the adapter is released before
        returning because transform() never runs to close it.

        Args:
            errors: List to append validation errors
            warnings: List to append validation warnings
            available_features: List of available features from previous operators
        """
        try:
            self._validate_config(errors=errors, warnings=warnings, available_features=available_features)
        finally:
            if self.validating_flow and hasattr(self, "adapter"):
                try:
                    self.adapter.close()
                except Exception as e:
                    logger.warning("Failed to close adapter after flow validation: %s", e)

    def _validate_config(self, *, errors: list[str], warnings: list[str], available_features: list[str]) -> None:
        """Run the base validation, then validate the config against the operator metadata attributes."""
        super().validate(errors=errors, warnings=warnings, available_features=available_features)

        metadata = self.get_metadata()
        attributes = metadata.get(OperatorConstants.Config.ATTRIBUTES, {})
        validate_config_from_metadata(config=self.config, attributes=attributes, errors=errors)

        provider_config: dict = self.config.get(OperatorConstants.Config.PROVIDER_CONFIG, {})

        # Validate provider_config required fields via the adapter's own Pydantic schema.
        # This keeps VectorDBOperator provider-agnostic: adding a new adapter only requires
        # its config model to declare required fields — no if/elif changes here.
        try:
            schema_cls = self.adapter.get_config_schema() if hasattr(self, "adapter") else self._schema_cls
            schema_cls.model_validate(provider_config)
        except ValidationError as exc:
            errors.extend(format_pydantic_errors(exc=exc))

        # Provider-specific mapping/configuration checks (optional hook; default reports nothing).
        if hasattr(self, "adapter"):
            self.adapter.validate_configuration(errors=errors, warnings=warnings)

        # Reject index settings that cannot work with the vector kinds produced upstream (e.g. BIN_* without
        # a binary vector feature). Only possible when the validator supplied the propagated feature types.
        feature_types: dict[str, str | None] | None = self.config.get(DocpipeConstants.VALIDATION_FEATURE_TYPES)
        if feature_types is not None and not errors and hasattr(self, "adapter"):
            try:
                self.adapter.validate_vector_feature_types(feature_types=feature_types)
            except DocpipeException as exc:
                errors.append(sanitize_exception(exc=exc, config_key=f"{self.short_name}.provider_config"))

        # Reject unknown operation values instead of silently falling back to write mode.
        if self.operation not in self._VALID_OPERATIONS:
            errors.append(
                f"Unsupported VectorDB operation '{self.operation}'. Must be one of {sorted(self._VALID_OPERATIONS)}."
            )
            return

        # In delete mode, feature mappings and mandatory features are not required.
        if self.operation == "delete":
            if self.reference_scheme != "slack":
                errors.append(f"VectorDB delete mode requires reference_scheme='slack', got '{self.reference_scheme}'")
            return

        # Validate that feature mappings are present.
        feature_mappings: list[dict[str, str]] = self.config.get(OperatorConstants.Config.FEATURE_MAPPINGS, [])
        op_available_features: dict = self.config.get(OperatorConstants.Config.AVAILABLE_FEATURES, {})
        if op_available_features and not feature_mappings:
            errors.append("The mappings from features to the collection columns is not provided")

        # Validate that every mandatory_for_vector_db feature has a feature mapping.
        # Mirrors enterprise validate_mandatory_feature_mappings(): a VectorDB write
        # will fail at runtime if a mandatory feature has no mapped column.
        if feature_mappings and op_available_features:
            mapped_feature_names: set[str] = {
                entry["feature_name"] for entry in feature_mappings if "feature_name" in entry
            }
            mandatory_missing = [
                name
                for name, meta in op_available_features.items()
                if meta.get(OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB, False)
                and name not in mapped_feature_names
            ]
            if mandatory_missing:
                errors.append("Mappings are missing for mandatory features: " + ", ".join(sorted(mandatory_missing)))

    def purge_by_predicates(self, *, predicates: list[dict[str, Any]]) -> int:
        """Purge rows matching selector predicates from the underlying vector store.

        Args:
            predicates: List of predicate dictionaries where every key-value pair in a
                dictionary is AND-ed together and multiple dictionaries are OR-ed.

        Returns:
            Number of rows removed (0 when the collection is absent or no rows match).

        Raises:
            NotImplementedError: If the configured vector database provider does not support purging.
            ValueError: If a predicate value fails validation.
            DocpipeException: If schema validation or the backend delete fails.
        """
        return self.adapter.purge_by_predicates(predicates=predicates)

    def _close_adapter_safely(self) -> None:
        """Close the adapter while sanitizing and logging any cleanup errors."""
        if not hasattr(self, "adapter"):
            return
        try:
            self.adapter.close()
        except Exception as e:
            logger.warning(
                "Failed to close adapter: %s",
                sanitize_exception(exc=e, config_key=f"{self.short_name}.provider_config"),
                extra=self.common_log_arguments,
            )

    def _transform_delete(self, *, table: pa.Table | None) -> tuple[list[pa.Table], dict[str, Any]]:
        """Execute delete mode: derive purge predicates from event reference and purge matching rows."""
        metadata: dict[str, Any] = self.create_base_metadata(total_docs_count=1)
        try:
            if self.reference_scheme != "slack":
                metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.FAILED.value
                raise FlowExecutionFailedException(
                    f"VectorDB delete mode requires reference_scheme='slack', got '{self.reference_scheme}'"
                )

            file_reference: str | None = (
                self.input_event.file_reference if self.input_event is not None else self.config.get("file_reference")
            )
            if not file_reference:
                metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.FAILED.value
                raise FlowExecutionFailedException("VectorDB delete mode missing file_reference in input_event")

            try:
                parsed = SlackReferenceParser.parse(reference=file_reference)
            except ValueError as exc:
                metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.FAILED.value
                raise FlowExecutionFailedException(f"Failed to parse Slack reference for delete: {exc}") from exc

            if parsed.kind == "message":
                predicates = [{"channel_id": parsed.channel_id, "message_ts": parsed.key}]
            elif parsed.kind == "file":
                predicates = [{"source_id": parsed.source_id}]
            else:
                metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.FAILED.value
                raise FlowExecutionFailedException(
                    f"Delete mode does not support Slack reference kind '{parsed.kind}': '{parsed.source_id}'"
                )

            try:
                purged_count = self.purge_by_predicates(predicates=predicates)
                logger.info(
                    "Purged %s rows matching predicates %s",
                    purged_count,
                    predicates,
                    extra=self.common_log_arguments,
                )
                metadata[Metrics.External.PROCESSED_DOCS] = 1
                metadata["purged_rows_count"] = purged_count
                metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.COMPLETED.value
                out_table = table if table is not None else pa.table({})
                return [out_table], metadata
            except Exception as exc:
                metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.FAILED.value
                raise FlowExecutionFailedException(
                    f"Purge failed: {sanitize_exception(exc=exc, config_key=f'{self.short_name}.provider_config')}"
                ) from exc
        finally:
            self._close_adapter_safely()

    def transform(self, table: pa.Table | None, file_name: str | None = None) -> tuple[list[pa.Table], dict[str, Any]]:
        """Transform the input table by indexing documents or executing delete mode.

        In write mode (default), indexes document chunks and embeddings into the configured
        vector database with batch processing, auto-detected vector dimensions, and stale
        chunk cleanup (strict replacement in streaming execution).

        In delete mode (``operation="delete"``), derives purge selector predicates from the
        runtime ``input_event`` reference and purges matching rows without writing.

        Args:
            table: Input PyArrow table containing document rows and embeddings, or ``None``
                in delete mode where no upstream table is required.
            file_name: Optional source file name passed by the table transform framework.

        Returns:
            Tuple of ``([output_table], metadata)``.

        Raises:
            FlowExecutionFailedException: If the operation mode is unsupported, delete-mode
                reference parsing or purging fails, or streaming stale-chunk cleanup fails.

        Metrics:
            Document-level metrics:
            - processed_docs: Count of documents successfully processed (all chunks indexed)
            - failed_docs_count: Count of documents that failed (preparation or any chunk failure)

            Chunk-level metrics:
            - chunks_indexed_successfully: Count of chunks successfully indexed
            - chunks_failed_to_index: Count of chunks that failed to index
            - total_chunks_to_index: Total count of chunks prepared for indexing

            Important: If ANY chunk of a document fails to index, the entire document is marked as failed.
        """
        if self.operation == "delete":
            return self._transform_delete(table=table)
        if self.operation not in self._VALID_OPERATIONS:
            try:
                raise FlowExecutionFailedException(
                    f"Unsupported VectorDB operation '{self.operation}'. Must be one of {sorted(self._VALID_OPERATIONS)}."
                )
            finally:
                self._close_adapter_safely()

        if table is None:
            table = pa.table({})

        unique_doc_ids, doc_hash_to_id, doc_hash_to_name, file_ids = self._build_doc_id_mappings(table=table)
        total_unique_docs = len(unique_doc_ids) if unique_doc_ids else table.num_rows

        # Initialize metadata
        metadata: dict[str, Any] = self.create_base_metadata(total_docs_count=total_unique_docs)
        metadata[NUMBER_OF_BATCHES_KEY] = 0

        try:
            self._cleanup_soft_deleted_documents()

            if table.num_rows == 0:
                logger.warning("Empty table provided", extra=self.common_log_arguments)
                return [table], metadata

            return self._transform_internal(
                table=table,
                unique_doc_ids=unique_doc_ids,
                doc_hash_to_id=doc_hash_to_id,
                doc_hash_to_name=doc_hash_to_name,
                file_ids=file_ids,
                metadata=metadata,
            )
        except FlowExecutionFailedException:
            metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.FAILED.value
            raise
        finally:
            self._close_adapter_safely()

    def _transform_internal(
        self,
        *,
        table: pa.Table,
        unique_doc_ids: set[str],
        doc_hash_to_id: dict[str, str],
        doc_hash_to_name: dict[str, str],
        file_ids: set[str],
        metadata: dict[str, Any],
    ) -> tuple[list[pa.Table], dict[str, Any]]:
        """Core transform logic. Called by transform(); adapter.close() is guaranteed by the caller."""
        # Validate required doc_id column
        if self.doc_id_column not in table.column_names:
            missing_doc_id_msg: str = f"Required column '{self.doc_id_column}' not found in table"
            logger.error(missing_doc_id_msg, extra=self.common_log_arguments)
            metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.FAILED.value
            return [table], metadata

        vector_columns, dimension_mapping = self._resolve_vector_dimensions(table=table, metadata=metadata)
        if dimension_mapping is None:
            return [table], metadata

        # Create the index when absent, validate its schema when present
        index_ok = self._ensure_index_ready(
            dimension_mapping=dimension_mapping,
            unique_doc_ids=unique_doc_ids,
            doc_hash_to_id=doc_hash_to_id,
            doc_hash_to_name=doc_hash_to_name,
            metadata=metadata,
        )
        if not index_ok:
            return [table], metadata

        documents, chunk_id_to_doc_id = self._prepare_documents(
            table=table,
            vector_columns=vector_columns,
            doc_hash_to_id=doc_hash_to_id,
            metadata=metadata,
        )

        self._cleanup_stale_pks(
            documents=documents,
            chunk_id_to_doc_id=chunk_id_to_doc_id,
            doc_hash_to_id=doc_hash_to_id,
            file_ids=file_ids,
        )

        ok = self._index_and_record_results(
            table=table,
            documents=documents,
            chunk_id_to_doc_id=chunk_id_to_doc_id,
            doc_hash_to_id=doc_hash_to_id,
            doc_hash_to_name=doc_hash_to_name,
            metadata=metadata,
        )
        if not ok:
            return [table], metadata

        try:
            self.adapter.refresh_index()
        except Exception as e:
            logger.warning(
                "Failed to refresh index: %s",
                sanitize_exception(exc=e, config_key=f"{self.short_name}.provider_config"),
                extra=self.common_log_arguments,
            )

        return [table], metadata

    # ------------------------------------------------------------------
    # Private helpers — each covers one logical phase of transform()
    # ------------------------------------------------------------------

    def _build_doc_id_mappings(self, *, table: pa.Table) -> tuple[set[str], dict[str, str], dict[str, str], set[str]]:
        """Build unique doc-ID sets and hash→id/name mappings from the table."""
        # Count unique documents (not chunks) for accurate documents_in_scope.
        # Also build mappings between doc_id_hash and the raw id column value
        # (file_id). Both are needed: unique_doc_ids drives document-level
        # iteration; file_ids drives stale-PK lookup (both adapters are keyed
        # by file_id so the query and the new-PK set use the same key space).
        unique_doc_ids: set[str] = set()
        doc_hash_to_id: dict[str, str] = {}
        doc_hash_to_name: dict[str, str] = {}
        file_ids: set[str] = set()
        id_column = OperatorConstants.Misc.ID

        if self.doc_id_column and self.doc_id_column in table.column_names:
            # Read each needed column once (columnar) instead of per-cell as_py() calls.
            doc_hashes = table[self.doc_id_column].to_pylist()
            original_ids = table[id_column].to_pylist() if id_column in table.column_names else None
            names = table["name"].to_pylist() if "name" in table.column_names else None
            for idx, raw_hash in enumerate(doc_hashes):
                if not raw_hash:
                    continue
                doc_hash = str(raw_hash)
                unique_doc_ids.add(doc_hash)
                # Identity is the row's id when usable, else the document ID, matching chunk-key generation.
                original_id = original_ids[idx] if original_ids is not None else None
                identity = str(original_id) if original_id else doc_hash
                doc_hash_to_id[doc_hash] = identity
                file_ids.add(identity)
                name_val = names[idx] if names is not None else None
                if name_val:
                    doc_hash_to_name[doc_hash] = str(name_val)

        return unique_doc_ids, doc_hash_to_id, doc_hash_to_name, file_ids

    def _resolve_vector_dimensions(
        self, *, table: pa.Table, metadata: dict[str, Any]
    ) -> tuple[list[str], dict[str, int] | None]:
        """Identify vector columns and auto-detect their dimensions.

        Returns (vector_columns, dimension_mapping).
        Returns (vector_columns, None) and sets NODE_STATUS=FAILED when detection
        is required but fails so the caller can short-circuit.
        """
        # Identify all dense (float) and binary vector columns from available_features
        vector_columns = [
            col_name
            for col_name, feature_config in self.config.get(OperatorConstants.Config.AVAILABLE_FEATURES, {}).items()
            if is_dense_or_binary_vector_feature(feature_config=feature_config)
            and feature_config.get("available_for_vector_db", False)
        ]

        # Handle sparse vector mode
        if self.add_sparse_vector:
            # Sparse mode: dense embeddings are optional
            if not vector_columns:
                logger.info("Pure sparse vector mode: no dense embeddings, using BM25 only")
                return vector_columns, {}  # No dense vectors to detect
            # Dual mode: detect dimensions for dense vectors
            dimension_mapping = self.adapter.detect_all_vector_dimensions(table, vector_columns=vector_columns)
            logger.info(
                "Sparse + dense mode: detected dimensions for %s column(s): %s",
                len(vector_columns),
                dimension_mapping,
                extra=self.common_log_arguments,
            )
            return vector_columns, dimension_mapping
        # Dense-only mode: at least one dense vector column required
        if not vector_columns:
            error_msg = "No vector columns found in available_features. Cannot proceed without embeddings."
            logger.error(error_msg, extra=self.common_log_arguments)
            metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.FAILED.value
            return vector_columns, None

        logger.info(
            "Detecting dimensions for %s vector column(s): %s",
            len(vector_columns),
            vector_columns,
            extra=self.common_log_arguments,
        )

        # Auto-detect dimensions for all vector columns
        dimension_mapping = self.adapter.detect_all_vector_dimensions(table, vector_columns=vector_columns)

        if not dimension_mapping:
            error_msg = f"Failed to auto-detect dimensions for vector columns: {vector_columns}"
            logger.error(error_msg, extra=self.common_log_arguments)
            metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.FAILED.value
            return vector_columns, None

        logger.info("Auto-detected dimensions: %s", dimension_mapping, extra=self.common_log_arguments)
        return vector_columns, dimension_mapping

    def _ensure_index_ready(
        self,
        *,
        dimension_mapping: dict[str, int],
        unique_doc_ids: set[str],
        doc_hash_to_id: dict[str, str],
        doc_hash_to_name: dict[str, str],
        metadata: dict[str, Any],
    ) -> bool:
        """Create or validate the index. Returns False (and updates metadata) on failure."""
        try:
            if self.adapter.index_exists():
                logger.info("Resource already exists, validating schema", extra=self.common_log_arguments)
                self.adapter.validate_existing_schema(dimension_mapping=dimension_mapping)
            else:
                self.adapter.create_index(dimension_mapping=dimension_mapping)
            return True
        except Exception as e:
            safe_error = sanitize_exception(exc=e, config_key=f"{self.short_name}.provider_config")
            logger.error("Failed to create or validate index: %s", safe_error, extra=self.common_log_arguments)
            # Mark all unique documents as failed when index creation fails
            # Use original document IDs (from 'id' column) for consistency
            for doc_hash in unique_doc_ids:
                original_id = doc_hash_to_id.get(doc_hash, doc_hash)
                self.record_failed_document(
                    metadata=metadata,
                    doc_id=original_id,
                    doc_name=doc_hash_to_name.get(doc_hash, original_id),
                    reason=f"Failed to create index: {safe_error}",
                )
            metadata[Metrics.External.PROCESSED_DOCS] = 0
            metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.FAILED.value
            return False

    def _prepare_file_based_chunks(
        self,
        *,
        row_data: dict[str, Any],
        doc_id: str,
        chunks_filepath: str,
        vector_column_generators: dict[str, Any],
        id_column: str,
    ) -> list[tuple[str, dict[str, Any]]]:
        """Stream chunks and embeddings from memory-mapped files for one document."""
        # Parse chunk data (it's a JSON string)
        import json

        result: list[tuple[str, dict[str, Any]]] = []
        chunks_gen = yield_chunks_from_file(chunks_filepath)
        # Create list of (column_name, generator) tuples for zip
        vec_col_names = list(vector_column_generators.keys())
        vec_gens = [vector_column_generators[col] for col in vec_col_names]

        # Zip all generators together with chunks
        for chunk_idx, chunk_and_embeddings in enumerate(zip(chunks_gen, *vec_gens, strict=True)):
            chunk_row_data: dict[str, Any] = row_data.copy()
            # First element is chunk_data, rest are embeddings
            chunk_data = chunk_and_embeddings[0]
            chunk_embeddings = chunk_and_embeddings[1:]

            # Add embeddings from all vector columns (packed binary vectors stream as raw bytes)
            for vec_col, chunk_embedding in zip(vec_col_names, chunk_embeddings, strict=True):
                chunk_row_data[vec_col] = (
                    chunk_embedding if isinstance(chunk_embedding, bytes) else chunk_embedding.tolist()
                )

            chunk_dict = json.loads(chunk_data) if isinstance(chunk_data, str) else chunk_data
            if isinstance(chunk_dict, dict):
                for k, v in chunk_dict.items():
                    if k != OperatorConstants.Columns.CHUNK:
                        chunk_row_data[k] = v
                chunk_text: str = chunk_dict.get(OperatorConstants.Columns.CHUNK, "")
            else:
                chunk_text = ""

            if chunk_text:
                # Strip DocLang XML if present before indexing. ChunkerOperator normally produces
                # plain text, but external chunkers or custom pipelines may not — strip defensively.
                if self.doc_format == OperatorConstants.DocFormat.DOCLANG:
                    chunk_text = OperatorUtils.doclang_to_markdown(chunk_text)
                chunk_row_data[OperatorConstants.Columns.DOC_COLUMN_DEFAULT] = chunk_text

            file_id: str = str(row_data.get(id_column) or doc_id)
            chunk_pk: str = self.adapter.generate_chunk_pk(
                file_id=file_id, chunk_index=chunk_idx, chunk_content=chunk_text
            )
            result.append((chunk_pk, chunk_row_data))

        return result

    def _prepare_memory_based_chunks(
        self,
        *,
        row_data: dict[str, Any],
        doc_id: str,
        num_chunks: int,
        vector_column_data: dict[str, Any],
        id_column: str,
    ) -> list[tuple[str, dict[str, Any]]]:
        """Build chunk documents from in-memory chunk lists for one document."""
        result: list[tuple[str, dict[str, Any]]] = []
        chunked_content_list: list[dict[str, Any]] = row_data.get(OperatorConstants.Columns.CHUNKED_CONTENT, [])

        for chunk_idx in range(num_chunks):
            chunk_row_data: dict[str, Any] = row_data.copy()

            # Add embeddings from all vector columns
            for vec_col, embeddings_list in vector_column_data.items():
                if chunk_idx < len(embeddings_list):
                    chunk_row_data[vec_col] = embeddings_list[chunk_idx]

            # Replace content field with chunk-specific text and extract chunk metadata.
            chunk_text = ""
            if chunk_idx < len(chunked_content_list):
                chunk_item = chunked_content_list[chunk_idx]
                if isinstance(chunk_item, dict):
                    for k, v in chunk_item.items():
                        if k != OperatorConstants.Columns.CHUNK:
                            chunk_row_data[k] = v
                    chunk_text = chunk_item.get(OperatorConstants.Columns.CHUNK, "")
                if chunk_text:
                    # Strip DocLang XML if present before indexing. ChunkerOperator normally produces
                    # plain text, but external chunkers or custom pipelines may not — strip defensively.
                    if self.doc_format == OperatorConstants.DocFormat.DOCLANG:
                        chunk_text = OperatorUtils.doclang_to_markdown(chunk_text)
                    chunk_row_data[OperatorConstants.Columns.DOC_COLUMN_DEFAULT] = chunk_text

            file_id: str = str(row_data.get(id_column) or doc_id)
            chunk_pk: str = self.adapter.generate_chunk_pk(
                file_id=file_id, chunk_index=chunk_idx, chunk_content=chunk_text
            )
            result.append((chunk_pk, chunk_row_data))

        return result

    def _prepare_documents(
        self,
        *,
        table: pa.Table,
        vector_columns: list[str],
        doc_hash_to_id: dict[str, str],
        metadata: dict[str, Any],
    ) -> tuple[list[tuple[str, dict[str, Any]]], dict[str, str]]:
        """Iterate table rows and build (chunk_pk, row_data) pairs for bulk indexing.

        Returns (documents, chunk_id_to_doc_id).
        """
        id_column = OperatorConstants.Misc.ID
        # Prepare documents for bulk indexing
        documents: list[tuple[str, dict[str, Any]]] = []
        # Map chunk IDs back to original document IDs for failure tracking
        chunk_id_to_doc_id: dict[str, str] = {}
        # Convert once to columnar Python lists, then slice rows from them.
        column_names = table.column_names
        columns: dict[str, list[Any]] = {name: table[name].to_pylist() for name in column_names}

        for idx in range(table.num_rows):
            row_data: dict[str, Any] = {}
            try:
                # Extract row data
                for col_name in column_names:
                    row_data[col_name] = columns[col_name][idx]

                # Get document ID
                row_doc_id: Any = row_data.get(self.doc_id_column)
                if not row_doc_id:
                    logger.warning(
                        "Missing document ID at row %s",
                        idx,
                        extra=self.common_log_arguments,
                    )
                    self.record_skipped_document(
                        metadata=metadata,
                        doc_id=f"row_{idx}",
                        doc_name=f"row_{idx}",
                        reason="Missing document ID",
                    )
                    continue

                doc_id: str = str(row_doc_id)

                chunks = self._extract_chunks_for_row(
                    row_data=row_data,
                    doc_id=doc_id,
                    vector_columns=vector_columns,
                    id_column=id_column,
                )
                if chunks is None:
                    # Non-chunked: convert DocLang XML to clean text if needed before indexing
                    if (
                        self.doc_format == OperatorConstants.DocFormat.DOCLANG
                        and OperatorConstants.Columns.DOC_COLUMN_DEFAULT in row_data
                    ):
                        raw_content = row_data[OperatorConstants.Columns.DOC_COLUMN_DEFAULT]
                        if isinstance(raw_content, str):
                            row_data[OperatorConstants.Columns.DOC_COLUMN_DEFAULT] = OperatorUtils.doclang_to_markdown(
                                raw_content
                            )
                    documents.append((doc_id, row_data))
                else:
                    for chunk_pk, chunk_row_data in chunks:
                        documents.append((chunk_pk, chunk_row_data))
                        chunk_id_to_doc_id[chunk_pk] = doc_id

            except Exception as e:
                safe_error = sanitize_exception(exc=e, config_key=f"{self.short_name}.provider_config")
                logger.error(
                    "Error preparing document at row %s: %s",
                    idx,
                    safe_error,
                    extra=self.common_log_arguments,
                )
                self.record_failed_document(
                    metadata=metadata,
                    doc_id=f"row_{idx}",
                    doc_name=row_data.get("name") or f"row_{idx}",
                    reason=safe_error,
                )

        return documents, chunk_id_to_doc_id

    def _extract_chunks_for_row(
        self,
        *,
        row_data: dict[str, Any],
        doc_id: str,
        vector_columns: list[str],
        id_column: str,
    ) -> list[tuple[str, dict[str, Any]]] | None:
        """Return chunk list for a chunked row, or None if the row is not chunked."""
        # Check if we have chunked content
        chunked_content_value: Any = row_data.get(OperatorConstants.Columns.CHUNKED_CONTENT)

        # Determine if chunked based on chunked_content structure
        is_chunked: bool = False
        chunks_filepath: str | None = None

        if isinstance(chunked_content_value, dict) and DocpipeConstants.CHUNKS_MEMMAP_FILE in chunked_content_value:
            # File references for chunks
            chunks_filepath = chunked_content_value[DocpipeConstants.CHUNKS_MEMMAP_FILE]
            is_chunked = True
            logger.debug(
                "Detected file references for chunked data - chunks: %s",
                chunks_filepath,
                extra=self.common_log_arguments,
            )
        elif isinstance(chunked_content_value, list) and len(chunked_content_value) > 0:
            # In-memory chunks
            is_chunked = True
            logger.debug(
                "Detected in-memory chunked content with %s chunks for doc %s",
                len(chunked_content_value),
                doc_id,
                extra=self.common_log_arguments,
            )

        if not is_chunked:
            return None

        # Collect embeddings data for all vector columns
        vector_column_data: dict[str, Any] = {}
        vector_column_filepaths: dict[str, str] = {}
        vector_column_generators: dict[str, Any] = {}
        num_chunks: int | None = None

        for vec_col in vector_columns:
            embeddings_value: Any = row_data.get(vec_col)

            if embeddings_value is None:
                continue

            num_chunks = self._collect_embedding_for_column(
                vec_col=vec_col,
                embeddings_value=embeddings_value,
                doc_id=doc_id,
                num_chunks=num_chunks,
                vector_column_data=vector_column_data,
                vector_column_filepaths=vector_column_filepaths,
                vector_column_generators=vector_column_generators,
            )

        if chunks_filepath and not vector_column_filepaths:
            raise ValueError(
                f"Document {doc_id} has memory-mapped chunks but no memory-mapped embeddings column; "
                "memory-mapped chunks require an embeddings column (sparse-only runs need in-memory chunks)"
            )

        # Process chunks
        if chunks_filepath and vector_column_filepaths:
            # File-based streaming for memory efficiency
            logger.debug(
                "Using yield for streaming %s vector columns from files",
                len(vector_column_filepaths),
                extra=self.common_log_arguments,
            )
            return self._prepare_file_based_chunks(
                row_data=row_data,
                doc_id=doc_id,
                chunks_filepath=chunks_filepath,
                vector_column_generators=vector_column_generators,
                id_column=id_column,
            )

        # In-memory processing
        chunked_content_list: list[dict[str, Any]] = row_data.get(OperatorConstants.Columns.CHUNKED_CONTENT, [])
        # Determine number of chunks from chunked_content or in-memory embeddings
        if num_chunks is None:
            num_chunks = len(chunked_content_list)
        return self._prepare_memory_based_chunks(
            row_data=row_data,
            doc_id=doc_id,
            num_chunks=num_chunks,
            vector_column_data=vector_column_data,
            id_column=id_column,
        )

    def _collect_embedding_for_column(
        self,
        *,
        vec_col: str,
        embeddings_value: Any,
        doc_id: str,
        num_chunks: int | None,
        vector_column_data: dict[str, Any],
        vector_column_filepaths: dict[str, str],
        vector_column_generators: dict[str, Any],
    ) -> int | None:
        """Classify one embedding value as file-based or in-memory and register it.

        Returns the updated num_chunks value.
        """
        # Check if file reference
        if isinstance(embeddings_value, dict) and DocpipeConstants.EMBEDDINGS_MEMMAP_FILE in embeddings_value:
            embeddings_filepath = embeddings_value[DocpipeConstants.EMBEDDINGS_MEMMAP_FILE]
            vector_column_filepaths[vec_col] = embeddings_filepath
            # Get dimension and create generator
            dim = read_embedding_metadata(embeddings_filepath)
            vector_column_generators[vec_col] = yield_embeddings_from_memmap_file(embeddings_filepath, dim)
        elif isinstance(embeddings_value, list) and len(embeddings_value) > 0:
            # In-memory embeddings
            vector_column_data[vec_col] = embeddings_value
            # Validate chunk count consistency
            if num_chunks is None:
                num_chunks = len(embeddings_value)
            elif num_chunks != len(embeddings_value):
                raise ValueError(
                    f"Inconsistent chunk counts for doc {doc_id}: "
                    f"expected {num_chunks}, got {len(embeddings_value)} for column {vec_col}"
                )
        return num_chunks

    def _cleanup_stale_pks(
        self,
        *,
        documents: list[tuple[str, dict[str, Any]]],
        chunk_id_to_doc_id: dict[str, str],
        doc_hash_to_id: dict[str, str],
        file_ids: set[str],
    ) -> None:
        """Delete stale chunk PKs from a previous run before inserting the new set."""
        if not (documents and file_ids):
            return
        is_streaming = (
            self.config.get("execute_type") == "streaming"
            or self.input_event is not None
            or getattr(self, "execution_type", None) == "streaming"
        )
        try:
            # Build the set of new PKs per file_id from the prepared documents list.
            new_pks_by_file: dict[str, set[str]] = {}
            for chunk_pk, _ in documents:
                parent_doc_hash = chunk_id_to_doc_id.get(chunk_pk, chunk_pk)
                parent_file_id = doc_hash_to_id.get(parent_doc_hash, parent_doc_hash)
                new_pks_by_file.setdefault(parent_file_id, set()).add(chunk_pk)

            # Query existing PKs from the store for all files in this batch.
            existing_pks_by_file: dict[str, set[str]] = self.adapter.get_chunk_ids_for_documents(list(file_ids))

            pks_to_delete: list[str] = []
            if is_streaming:
                # In streaming execution, remove all existing keys (equal and stale) for incoming sources
                for existing_pks in existing_pks_by_file.values():
                    pks_to_delete.extend(existing_pks)
            else:
                # In batch execution, compute stale PKs = existing - new (per file_id)
                for file_id_key, existing_pks in existing_pks_by_file.items():
                    new_pks = new_pks_by_file.get(file_id_key, set())
                    pks_to_delete.extend(existing_pks - new_pks)

            if pks_to_delete:
                logger.info(
                    "Deleting %s chunk(s) before insert (streaming=%s)",
                    len(pks_to_delete),
                    is_streaming,
                    extra=self.common_log_arguments,
                )
                _, failed_deletions = self.adapter.delete_documents_by_ids(pks_to_delete)
                if failed_deletions:
                    if is_streaming:
                        raise FlowExecutionFailedException(
                            f"Failed to delete {failed_deletions} stale/existing chunk(s) in streaming execution"
                        )
                    logger.warning(
                        "%s stale chunk(s) could not be deleted and remain in the store (insert will proceed)",
                        failed_deletions,
                        extra=self.common_log_arguments,
                    )

        except Exception as e:
            if is_streaming:
                if isinstance(e, FlowExecutionFailedException):
                    raise
                raise FlowExecutionFailedException(
                    f"Stale PK cleanup failed in streaming execution: {sanitize_exception(exc=e, config_key=f'{self.short_name}.provider_config')}"
                ) from e
            logger.warning(
                "Stale PK cleanup failed (insert will proceed): %s",
                sanitize_exception(exc=e, config_key=f"{self.short_name}.provider_config"),
                extra=self.common_log_arguments,
            )

    def _cleanup_soft_deleted_documents(self) -> None:
        """Delete chunks for soft-deleted documents from the vector store."""
        job_id = self.job_id
        if not job_id:
            return

        try:
            from docpipe.core.incremental_metadata import get_incremental_update_service

            incremental_service = get_incremental_update_service()
            soft_deleted_doc_ids = incremental_service.get_soft_deleted_doc_ids(job_id=job_id)
            if not soft_deleted_doc_ids:
                return

            logger.info(
                "Cleaning up %s soft-deleted documents in vector store",
                len(soft_deleted_doc_ids),
                extra=self.common_log_arguments,
            )

            existing_pks_by_file = self.adapter.get_chunk_ids_for_documents(list(soft_deleted_doc_ids))
            chunks_to_delete: list[str] = []
            for file_id_pks in existing_pks_by_file.values():
                chunks_to_delete.extend(file_id_pks)

            if chunks_to_delete:
                logger.info(
                    "Deleting %s chunk(s) for soft-deleted documents from vector store",
                    len(chunks_to_delete),
                    extra=self.common_log_arguments,
                )
                self.adapter.delete_documents_by_ids(chunks_to_delete)

        except Exception as e:
            logger.error(
                "Failed to clean up soft-deleted documents in vector store: %s",
                e,
                extra=self.common_log_arguments,
            )
            try:
                from docpipe.core.incremental_metadata import get_incremental_update_service

                incremental_service = get_incremental_update_service()
                incremental_service.unmark_soft_deleted_docs(job_id=job_id)
                logger.info(
                    "Rolled back soft-deleted documents in incremental metadata store for job_id=%s",
                    job_id,
                    extra=self.common_log_arguments,
                )
            except Exception as rollback_err:
                logger.error(
                    "Failed to unmark soft-deleted docs during rollback: %s",
                    rollback_err,
                    extra=self.common_log_arguments,
                )
            raise FlowExecutionFailedException(f"Failed to clean up soft-deleted documents in vector store: {e}") from e

    def _index_and_record_results(
        self,
        *,
        table: pa.Table,
        documents: list[tuple[str, dict[str, Any]]],
        chunk_id_to_doc_id: dict[str, str],
        doc_hash_to_id: dict[str, str],
        doc_hash_to_name: dict[str, str],
        metadata: dict[str, Any],
    ) -> bool:
        """Index documents and populate chunk/document-level metrics. Returns False on total failure."""
        # Index documents using adapter
        try:
            success_count, failed_chunks = self.adapter.index_documents(documents)
            metadata[NUMBER_OF_BATCHES_KEY] = len(documents) // 100 + (1 if len(documents) % 100 else 0)

            # Track chunk-level metrics
            total_chunks_to_index = len(documents)
            chunks_failed_to_index = len(failed_chunks)
            chunks_indexed = success_count

            metadata[Metrics.External.TOTAL_CHUNKS_TO_INDEX] = total_chunks_to_index
            metadata[Metrics.External.CHUNKS_INDEXED_SUCCESSFULLY] = chunks_indexed
            metadata[Metrics.External.CHUNKS_FAILED_TO_INDEX] = chunks_failed_to_index

            # Track which original documents had chunk failures
            failed_doc_ids: set[str] = set()

            for failed_chunk in failed_chunks:
                error_info: dict[str, Any] = failed_chunk.get("index", {})
                failed_chunk_id: str = error_info.get("_id", "unknown")
                failure_reason: str = error_info.get("error", {}).get("reason", "Unknown error")

                # Determine original document ID
                original_doc_id = chunk_id_to_doc_id.get(failed_chunk_id, failed_chunk_id)

                # Only track document-level failure if we can determine the original document
                if original_doc_id:
                    failed_doc_ids.add(original_doc_id)
                    logger.warning(
                        "Chunk indexing failed: %s (document: %s) - %s",
                        failed_chunk_id,
                        original_doc_id,
                        failure_reason[:100],
                        extra=self.common_log_arguments,
                    )
                else:
                    logger.warning(
                        "Chunk indexing failed: %s - %s",
                        failed_chunk_id,
                        failure_reason[:100],
                        extra=self.common_log_arguments,
                    )

            # Record document-level failures for documents with any chunk failures
            for doc_id in failed_doc_ids:
                self.record_failed_document(
                    metadata=metadata,
                    doc_id=doc_id,
                    doc_name=doc_hash_to_name.get(doc_id, doc_id),
                    reason="One or more chunks failed to index",
                )

            # Calculate document-level metrics
            # processed_docs = total documents - (preparation failures + indexing failures)
            total_docs_processed = table.num_rows - metadata.get(Metrics.External.FAILED_DOCS_COUNT, 0)
            metadata[Metrics.External.PROCESSED_DOCS] = total_docs_processed

            logger.info(
                "VectorDB indexing complete: %s/%s documents processed, %s/%s chunks indexed successfully",
                total_docs_processed,
                table.num_rows,
                chunks_indexed,
                total_chunks_to_index,
                extra=self.common_log_arguments,
            )
            return True

        except Exception as e:
            safe_error = sanitize_exception(exc=e, config_key=f"{self.short_name}.provider_config")
            logger.error("Failed to index documents: %s", safe_error, extra=self.common_log_arguments)
            # Mark all documents as failed when the entire indexing operation fails
            # Use original document IDs (from 'id' column) for consistency
            unique_doc_hashes_from_chunks: set[str] = set()
            for doc_id, _ in documents:
                original_doc_hash = chunk_id_to_doc_id.get(doc_id, doc_id)
                unique_doc_hashes_from_chunks.add(original_doc_hash)

            for doc_hash in unique_doc_hashes_from_chunks:
                original_id = doc_hash_to_id.get(doc_hash, doc_hash)
                self.record_failed_document(
                    metadata=metadata,
                    doc_id=original_id,
                    doc_name=doc_hash_to_name.get(doc_hash, original_id),
                    reason=f"Indexing operation failed: {safe_error}",
                )
            metadata[Metrics.External.PROCESSED_DOCS] = 0
            metadata[Metrics.External.NODE_STATUS] = ExecutionStatus.FAILED.value
            return False

    def query_by_doc_names(self, doc_names: list[str], fields: list[str] | None = None) -> list[dict[str, Any]]:
        """
        Query documents by their names.

        Args:
            doc_names: List of document names to query
            fields: Optional list of fields to return

        Returns:
            List of matching documents
        """
        return list(self.adapter.query_by_doc_names(doc_names, fields))

    def delete_documents_by_ids(self, doc_ids: list[str]) -> tuple[int, int]:
        """
        Delete documents by their IDs.

        Args:
            doc_ids: List of document IDs to delete

        Returns:
            Tuple of (success_count, failed_count)
        """
        result = self.adapter.delete_documents_by_ids(doc_ids)
        return (int(result[0]), int(result[1]))

    def get_document_count(self) -> int:
        """Get total document count in the index."""
        return int(self.adapter.get_document_count())

    @staticmethod
    def _get_vectordb_provider_schemas() -> dict[str, Any]:
        """Return per-provider JSON Schema dicts for the provider_config field.

        Add a new entry here when registering a new VectorDB adapter.
        """
        from docpipe.core.operators.operator_utils import OperatorUtils
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.config import (
            ADAPTER_NAME as MILVUS_ADAPTER_NAME,
        )
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.config import (
            MilvusConfig,
        )
        from docpipe.core.operators.vectordb.adapters.outbound.opensearch.config import (
            ADAPTER_NAME as OPENSEARCH_ADAPTER_NAME,
        )
        from docpipe.core.operators.vectordb.adapters.outbound.opensearch.config import (
            OpenSearchConfig,
        )
        from docpipe.core.operators.vectordb.adapters.outbound.weaviate.config import (
            ADAPTER_NAME as WEAVIATE_ADAPTER_NAME,
        )
        from docpipe.core.operators.vectordb.adapters.outbound.weaviate.config import (
            WeaviateConfig,
        )

        return {
            OPENSEARCH_ADAPTER_NAME: OperatorUtils.model_schema_to_docpipe(
                schema=OpenSearchConfig.model_json_schema(),
                overrides={"applicability": OpenSearchConfig.applicability()},
            ),
            MILVUS_ADAPTER_NAME: OperatorUtils.model_schema_to_docpipe(
                schema=MilvusConfig.model_json_schema(),
                overrides={"applicability": MilvusConfig.applicability()},
            ),
            WEAVIATE_ADAPTER_NAME: OperatorUtils.model_schema_to_docpipe(schema=WeaviateConfig.model_json_schema()),
        }

    @staticmethod
    def _get_secret_fields_by_provider() -> dict[str, dict[str, list[str]]]:
        """Aggregate each vector store config class's secret-capable declarations per provider."""
        from docpipe.core.operators.secret_fields import build_provider_secret_fields
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.config import (
            ADAPTER_NAME as MILVUS_ADAPTER_NAME,
        )
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.config import MilvusConfig
        from docpipe.core.operators.vectordb.adapters.outbound.opensearch.config import (
            ADAPTER_NAME as OPENSEARCH_ADAPTER_NAME,
        )
        from docpipe.core.operators.vectordb.adapters.outbound.opensearch.config import OpenSearchConfig
        from docpipe.core.operators.vectordb.adapters.outbound.weaviate.config import (
            ADAPTER_NAME as WEAVIATE_ADAPTER_NAME,
        )
        from docpipe.core.operators.vectordb.adapters.outbound.weaviate.config import WeaviateConfig

        return build_provider_secret_fields(
            selector=OperatorConstants.Config.PROVIDER,
            prefix=OperatorConstants.Config.PROVIDER_CONFIG,
            classes={
                OPENSEARCH_ADAPTER_NAME: OpenSearchConfig,
                MILVUS_ADAPTER_NAME: MilvusConfig,
                WEAVIATE_ADAPTER_NAME: WeaviateConfig,
            },
        )

    @staticmethod
    def get_metadata() -> dict[str, Any]:
        """Get metadata about the operator including features and attributes.

        This metadata describes the generic vector database operator interface.
        Provider-specific parameters should be passed via the 'provider_config' configuration.
        """
        return {
            "secret_fields": [],
            "secret_fields_by_provider": VectorDBOperator._get_secret_fields_by_provider(),
            OperatorConstants.Misc.SDK: True,
            OperatorConstants.Misc.CATEGORY: VectorDBOperator.category.value,
            OperatorConstants.Misc.IS_OPERATOR_AVAILABLE: VectorDBOperator.is_available(),
            OperatorConstants.Misc.LABEL: "Vector Database",
            OperatorConstants.Config.DESCRIPTION: "Store documents and embeddings in vector databases for similarity search. Supports OpenSearch, Milvus, and Weaviate through adapters.",
            OperatorConstants.Config.FEATURES: {
                OperatorConstants.Columns.DOC_ID_HASH_DEFAULT: {
                    OperatorConstants.Misc.NAME: "Document ID",
                    OperatorConstants.Config.DESCRIPTION: "Unique identifier for the document",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                    OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB: True,
                    OperatorConstants.Misc.TYPE: "string",
                    OperatorConstants.Misc.IS_PRIMARY: True,
                    OperatorConstants.Misc.TAGS: [OperatorConstants.Misc.MANDATORY, OperatorConstants.Misc.PRIMARY],
                },
                OperatorConstants.Columns.EMBEDDINGS_COLUMN_DEFAULT: {
                    OperatorConstants.Misc.NAME: "Embeddings",
                    OperatorConstants.Config.DESCRIPTION: "Vector embeddings for similarity search",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                    OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB: True,
                    OperatorConstants.Misc.TYPE: "vector",
                    OperatorConstants.Misc.TAGS: [OperatorConstants.Misc.MANDATORY],
                },
                OperatorConstants.Columns.SPARSE_EMBEDDINGS_COLUMN_DEFAULT: {
                    OperatorConstants.Misc.NAME: "Sparse Embeddings",
                    OperatorConstants.Config.DESCRIPTION: "Sparse vector embeddings for hybrid search",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                    OperatorConstants.Misc.TYPE: OperatorConstants.Types.TYPE_VECTOR_SPARSE,
                    OperatorConstants.Misc.TAGS: [],
                },
                OperatorConstants.Columns.DOC_COLUMN_DEFAULT: {
                    OperatorConstants.Misc.NAME: "Document Content",
                    OperatorConstants.Config.DESCRIPTION: "The text content of the document",
                    OperatorConstants.Config.AVAILABLE_FOR_FILTER: True,
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                    OperatorConstants.Misc.TYPE: OperatorConstants.Types.TYPE_STRING,
                    OperatorConstants.Misc.TAGS: [],
                },
            },
            OperatorConstants.Config.ATTRIBUTES: {
                OperatorConstants.Config.PROVIDER: {
                    OperatorConstants.Misc.NAME: "Vector Database Provider",
                    OperatorConstants.Config.DESCRIPTION: "Type of vector database provider. Supported values: opensearch, milvus, weaviate.",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: PROVIDER_DEFAULT,
                    OperatorConstants.Config.VALID_VALUES: VectorStoreFactory.list_adapters(),
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                "operation": {
                    OperatorConstants.Misc.NAME: "Operation",
                    OperatorConstants.Config.DESCRIPTION: (
                        "VectorDB execution mode: 'write' (default) indexes documents, "
                        "'delete' purges matching rows by selector predicates."
                    ),
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: "write",
                    OperatorConstants.Config.VALID_VALUES: ["write", "delete"],
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                "reference_scheme": {
                    OperatorConstants.Misc.NAME: "Reference Scheme",
                    OperatorConstants.Config.DESCRIPTION: (
                        "Target reference scheme for delete mode ('slack' supported). "
                        "Required when operation is 'delete'."
                    ),
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: None,
                    OperatorConstants.Config.VALID_VALUES: ["slack"],
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                OperatorConstants.Columns.DOC_ID_COLUMN: {
                    OperatorConstants.Misc.NAME: "Document ID Column",
                    OperatorConstants.Config.DESCRIPTION: "Column containing document IDs",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: OperatorConstants.Columns.DOC_ID_HASH_DEFAULT,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                OperatorConstants.Columns.EMBEDDINGS_COLUMN: {
                    OperatorConstants.Misc.NAME: "Embeddings Column",
                    OperatorConstants.Config.DESCRIPTION: "Column containing dense vector embeddings",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: OperatorConstants.Columns.EMBEDDINGS_COLUMN_DEFAULT,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                OperatorConstants.Columns.SPARSE_EMBEDDINGS_COLUMN: {
                    OperatorConstants.Misc.NAME: "Sparse Embeddings Column",
                    OperatorConstants.Config.DESCRIPTION: "Column containing sparse vector embeddings for hybrid search",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.STRING,
                },
                OperatorConstants.VectorDB.VECTOR_DIMENSION: {
                    OperatorConstants.Misc.NAME: "Vector Dimension",
                    OperatorConstants.Config.DESCRIPTION: "Dimension of dense vector embeddings (auto-detected from data if not specified)",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: DEFAULT_VECTOR_DIMENSION,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.INTEGER,
                },
                OperatorConstants.Config.BATCH_SIZE: {
                    OperatorConstants.Misc.NAME: "Batch Size",
                    OperatorConstants.Config.DESCRIPTION: "Number of documents to index in each batch",
                    OperatorConstants.Config.REQUIRED: False,
                    OperatorConstants.Config.DEFAULT: DEFAULT_BATCH_SIZE,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.INTEGER,
                },
                OperatorConstants.Config.PROVIDER_CONFIG: {
                    OperatorConstants.Misc.NAME: "Provider-Specific Parameters",
                    OperatorConstants.Config.DESCRIPTION: (
                        "Provider-specific configuration parameters (JSON object). "
                        "Must include the resource name key required by the target backend "
                        "(e.g. index_name, collection_name, table_name). "
                        "Also accepts all connection and index parameters specific to the provider."
                    ),
                    OperatorConstants.Config.REQUIRED: True,
                    OperatorConstants.Misc.TYPE: AttributeDataTypes.JSON,
                    OperatorConstants.Config.PROVIDERS: VectorDBOperator._get_vectordb_provider_schemas(),
                },
            },
        }
