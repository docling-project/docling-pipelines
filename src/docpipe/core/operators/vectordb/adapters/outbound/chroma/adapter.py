# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Chroma vector store adapter.

This adapter implements the VectorStorePort interface for a Chroma server and Chroma Cloud.
"""

from typing import Any

import pyarrow as pa
from pydantic import BaseModel, ValidationError

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.chroma.batch_processor import ChromaBatchProcessor, chunk_pk
from docpipe.core.operators.vectordb.adapters.outbound.chroma.client_pool import ChromaLease, acquire_client
from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import (
    ADAPTER_NAME,
    ChromaConfig,
    binary_vector_error,
    several_vectors_error,
)
from docpipe.core.operators.vectordb.adapters.outbound.chroma.index_manager import ChromaIndexManager
from docpipe.core.operators.vectordb.adapters.outbound.factories.vector_store_factory import register_vector_store
from docpipe.core.operators.vectordb.ports.outbound.vector_store import VectorStorePort
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.integrations.secrets.secret_value import SecretValue, reveal_value
from docpipe.utils.infrastructure.exception_sanitizer import format_pydantic_errors
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.operators.vectordb_utils import (
    detect_all_vector_dimensions,
    detect_vector_dimension,
    is_binary_vector_feature,
)

logger = get_logger()


@register_vector_store
class ChromaAdapter(VectorStorePort):
    """Adapter for the Chroma vector database.

    Leases a shared client and wraps ChromaIndexManager and ChromaBatchProcessor to satisfy VectorStorePort.
    """

    ADAPTER_NAME = ADAPTER_NAME
    ADAPTER_DISPLAY_NAME = "Chroma"

    def __init__(self, **adapter_config: Any) -> None:
        mask_host = isinstance(adapter_config.get(OperatorConstants.VectorDB.HOST), SecretValue)
        adapter_config = {**reveal_value(adapter_config), "mask_host": mask_host}
        self._config: ChromaConfig | None = None
        self._lease: ChromaLease | None = None
        self._index_manager: ChromaIndexManager | None = None
        self._batch_processor: ChromaBatchProcessor | None = None
        try:
            # Also rejects mappings and features that cannot be stored, before the operator writes or deletes.
            config = ChromaConfig.model_validate(adapter_config)
        except ValidationError as exc:
            if adapter_config.get(DocpipeConstants.VALIDATING_FLOW):
                # validate() reports the same problems field by field; do not open a connection for them.
                logger.info("Chroma configuration is invalid; skipping the connection during flow validation")
                return
            # from None: the pydantic error text carries the offending input values (possibly credentials).
            raise self._configuration_error("; ".join(format_pydantic_errors(exc=exc))) from None

        self._config = config
        for notice in config.notices():
            logger.warning("%s", notice)
        self._lease = acquire_client(config=config)
        self._index_manager = ChromaIndexManager(lease=self._lease, config=config)
        self._batch_processor = ChromaBatchProcessor(
            lease=self._lease, index_manager=self._index_manager, config=config
        )

    @staticmethod
    def get_config_schema() -> type[BaseModel]:
        """Return the Pydantic config model class for Chroma."""
        return ChromaConfig

    @staticmethod
    def _configuration_error(message: str) -> DocpipeException:
        """Build a configuration error."""
        return DocpipeException(message=message, status_code=400, error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID)

    @staticmethod
    def validate_vector_feature_types(*, feature_types: dict[str, str | None]) -> None:
        """Reject binary vectors and several vectors, as far as flow validation knows the features."""
        binary = sorted(
            name for name, kind in feature_types.items() if is_binary_vector_feature(feature_config={"type": kind})
        )
        if binary:
            raise ChromaAdapter._configuration_error(binary_vector_error(features=binary))
        dense = sorted(name for name, kind in feature_types.items() if kind == OperatorConstants.Types.TYPE_VECTOR)
        if len(dense) > 1:
            raise ChromaAdapter._configuration_error(several_vectors_error(features=dense))

    @property
    def _index(self) -> ChromaIndexManager:
        """Return the index manager, or raise when the adapter was built from an invalid configuration."""
        if self._index_manager is None:
            raise self._configuration_error("The Chroma configuration is invalid, so no connection was opened")
        return self._index_manager

    @property
    def _records(self) -> ChromaBatchProcessor:
        """Return the batch processor, or raise when the adapter was built from an invalid configuration."""
        if self._batch_processor is None:
            raise self._configuration_error("The Chroma configuration is invalid, so no connection was opened")
        return self._batch_processor

    # --- Validation ---

    def validate_configuration(self, *, errors: list[str], warnings: list[str]) -> None:
        """Report ignored settings. The config schema reports the errors, also when no adapter can be built."""
        if self._config is not None:
            warnings.extend(self._config.notices())

    # --- Index lifecycle ---

    def index_exists(self) -> bool:
        """Check if the collection exists."""
        return self._index.get_collection() is not None

    def create_index(self, *, dimension_mapping: dict[str, int]) -> None:
        """Create the collection."""
        self._index.create_collection(dimension=self._expect_dimension(dimension_mapping))

    def validate_existing_schema(self, *, dimension_mapping: dict[str, int]) -> None:
        """Validate the existing collection against this run."""
        self._index.validate_collection(dimension=self._expect_dimension(dimension_mapping))

    def refresh_index(self) -> None:
        """Do nothing: Chroma makes writes visible without a refresh."""

    # --- Documents ---

    def index_documents(self, documents: list[tuple[str, dict[str, Any]]]) -> tuple[int, list[dict[str, Any]]]:
        """Upsert chunks into the collection."""
        return self._records.index_documents(documents=documents)

    def delete_documents_by_ids(self, doc_ids: list[str]) -> tuple[int, int]:
        """Delete records by ID. Raises when some were not deleted."""
        return self._records.delete_documents_by_ids(pks=doc_ids)

    def get_document_count(self) -> int:
        """Return the number of records in the collection."""
        return self._records.get_document_count()

    def get_chunk_ids_for_documents(self, doc_ids: list[str]) -> dict[str, set[str]]:
        """Return the stored record IDs of each document."""
        return self._records.get_chunk_ids_for_documents(file_ids=doc_ids)

    def query_by_doc_names(self, doc_names: list[str], fields: list[str] | None = None) -> list[dict[str, Any]]:
        """Return the records of the named documents."""
        return self._records.query_by_doc_names(doc_names=doc_names, fields=fields)

    def generate_chunk_pk(self, *, file_id: str, chunk_index: int, chunk_content: str) -> str:
        """Generate a positional record ID (the content is unused)."""
        return chunk_pk(file_id=file_id, chunk_index=chunk_index)

    def detect_vector_dimension(self, *, table: pa.Table, column_name: str | None = None) -> int | None:
        """Detect the vector dimension from an embeddings column."""
        default = self._config.vector_feature if self._config else OperatorConstants.Columns.EMBEDDINGS_COLUMN_DEFAULT
        return detect_vector_dimension(table=table, embeddings_column=column_name or default)

    def detect_all_vector_dimensions(self, table: pa.Table, *, vector_columns: list[str]) -> dict[str, int]:
        """Detect the dimensions of all given vector columns."""
        return detect_all_vector_dimensions(table=table, vector_columns=vector_columns)

    def close(self) -> None:
        """Give the shared client back. Safe to call more than once."""
        if self._lease is not None:
            self._lease.close()

    def _expect_dimension(self, dimension_mapping: dict[str, int]) -> int | None:
        """Return this run's vector dimension and use it to check vectors before they are sent."""
        dimension = next(iter(dimension_mapping.values()), None)
        self._records.dimension = dimension
        return dimension
