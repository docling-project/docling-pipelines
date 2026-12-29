# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pinecone vector store adapter implementing VectorStorePort."""

from typing import Any

import pyarrow as pa
from pydantic import BaseModel, ValidationError

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.factories.vector_store_factory import register_vector_store
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.batch_processor import PineconeBatchProcessor
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.client import PineconeClient
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.config import PineconeConfig
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.constants import (
    ADAPTER_DISPLAY_NAME,
    ADAPTER_NAME,
    DEFAULT_SPEC_TYPE,
    SPEC_POD,
)
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.index_manager import PineconeIndexManager
from docpipe.core.operators.vectordb.ports.outbound.vector_store import VectorStorePort
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.integrations.secrets.secret_value import reveal_value
from docpipe.utils.infrastructure.exception_sanitizer import format_pydantic_errors
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.operators.vectordb_utils import (
    detect_all_vector_dimensions,
    detect_vector_dimension,
    generate_positional_pk,
    is_binary_vector_feature,
)

logger = get_logger()


@register_vector_store
class PineconeAdapter(VectorStorePort):
    """Adapter for Pinecone vector database implementing VectorStorePort."""

    ADAPTER_NAME = ADAPTER_NAME
    ADAPTER_DISPLAY_NAME = ADAPTER_DISPLAY_NAME

    def __init__(self, **adapter_config: Any) -> None:
        adapter_config = reveal_value(adapter_config)
        self.index_name: str = adapter_config.get(OperatorConstants.VectorDB.INDEX_NAME, "")
        self.embeddings_column: str = adapter_config.get(
            OperatorConstants.Columns.EMBEDDINGS_COLUMN,
            OperatorConstants.Columns.EMBEDDINGS_COLUMN_DEFAULT,
        )
        self.add_sparse_vector: bool = bool(
            adapter_config.get(
                OperatorConstants.VectorDB.ADD_SPARSE_VECTOR,
                OperatorConstants.VectorDB.ADD_SPARSE_VECTOR_DEFAULT,
            )
        )
        self.available_features: dict[str, Any] = adapter_config.get(OperatorConstants.Config.AVAILABLE_FEATURES, {})
        self._schema_template_path_set: bool = bool(adapter_config.get("schema_template_path"))
        self.feature_mappings, self._acl_notice = self._drop_acl_mappings(
            feature_mappings=adapter_config.get(OperatorConstants.Config.FEATURE_MAPPINGS, []),
            available_features=self.available_features,
        )
        self._spec_type: str = str(adapter_config.get(OperatorConstants.VectorDB.SPEC_TYPE, DEFAULT_SPEC_TYPE))
        self._index_dimension: int | None = None
        self.client_manager: PineconeClient | None = None
        self.index_manager: PineconeIndexManager | None = None
        self.batch_processor: PineconeBatchProcessor | None = None

        validating_flow = bool(adapter_config.get(DocpipeConstants.VALIDATING_FLOW, False))
        try:
            config_model = PineconeConfig.model_validate(adapter_config)
        except ValidationError as exc:
            if validating_flow:
                logger.info("Pinecone configuration is invalid; skipping connection during flow validation")
                return
            raise DocpipeException(
                message="; ".join(format_pydantic_errors(exc=exc)),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            ) from None

        self.index_name = config_model.index_name
        self._spec_type = config_model.spec_type

        if self._schema_template_path_set:
            logger.warning(
                "schema_template_path is OpenSearch-specific and is not supported by Pinecone; it will be ignored"
            )
        if self._acl_notice:
            logger.warning(self._acl_notice)

        if validating_flow and config_model.api_key in (
            DocpipeConstants.VAULT_PLACEHOLDER,
            DocpipeConstants.VALIDATION_SECRET_SENTINEL,
        ):
            logger.info("Deferring Pinecone connection during flow validation due to Vault credential placeholder")
            return

        self.client_manager = PineconeClient(
            api_key=config_model.api_key,
            host=config_model.host,
            timeout=config_model.timeout,
        )
        self.client_manager.connect()

        try:
            secrets = self.client_manager.resolved_secrets
            self.index_manager = PineconeIndexManager(
                client_manager=self.client_manager,
                index_name=config_model.index_name,
                spec_type=config_model.spec_type,
                cloud=config_model.cloud,
                region=config_model.region,
                environment=config_model.environment,
                pod_type=config_model.pod_type,
                replicas=config_model.replicas,
                pods=config_model.pods,
                metric=config_model.metric,
                index_ready_timeout=config_model.index_ready_timeout,
                host=config_model.host,
                add_sparse_vector=self.add_sparse_vector,
                secrets=secrets,
            )
            self.batch_processor = PineconeBatchProcessor(
                client_manager=self.client_manager,
                index_name=config_model.index_name,
                namespace=config_model.namespace,
                spec_type=config_model.spec_type,
                batch_size=config_model.batch_size,
                available_features=self.available_features,
                feature_mappings=self.feature_mappings,
                embeddings_column=self.embeddings_column,
                secrets=secrets,
            )
        except Exception:
            self.client_manager.close()
            raise

    @staticmethod
    def get_config_schema() -> type[BaseModel]:
        """Return the Pydantic config model class for Pinecone."""
        return PineconeConfig

    @staticmethod
    def validate_vector_feature_types(*, feature_types: dict[str, str | None]) -> None:
        """Reject binary vector features, which Pinecone does not support."""
        binary_features = sorted(
            name for name, ftype in feature_types.items() if is_binary_vector_feature(feature_config={"type": ftype})
        )
        if binary_features:
            raise DocpipeException(
                message=(
                    f"Pinecone Error: Binary vector features are not supported (found: {', '.join(binary_features)}). "
                    "Remove 'quantization' from the embeddings operator or use a provider that supports binary vectors "
                    "(e.g. Milvus)."
                ),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

    def validate_configuration(self, *, errors: list[str], warnings: list[str]) -> None:
        """Report Pinecone-specific configuration and mapping issues during flow validation."""
        mapping_errors, mapping_warnings = self._mapping_problems()
        errors.extend(mapping_errors)
        warnings.extend(mapping_warnings)

    def create_index(self, *, dimension_mapping: dict[str, int]) -> None:
        """Create the Pinecone index if absent, or validate existing schema."""
        self._raise_on_mapping_errors()
        self._index_dimension = next(iter(dimension_mapping.values()), None)
        if self.index_manager:
            self.index_manager.create_index(dimension_mapping=dimension_mapping)

    def validate_existing_schema(self, *, dimension_mapping: dict[str, int]) -> None:
        """Validate an existing Pinecone index against runtime vector dimensions."""
        self._raise_on_mapping_errors()
        self._index_dimension = next(iter(dimension_mapping.values()), None)
        if self.index_manager:
            self.index_manager.validate_existing_schema(dimension_mapping=dimension_mapping)

    def refresh_index(self) -> None:
        """No-op for Pinecone (managed eventual consistency)."""
        return

    def index_exists(self) -> bool:
        """Check whether the Pinecone index exists."""
        return self.index_manager.index_exists() if self.index_manager else False

    def index_documents(self, documents: list[tuple[str, dict[str, Any]]]) -> tuple[int, list[dict[str, Any]]]:
        """Upsert document chunks to Pinecone."""
        if not self.batch_processor:
            return 0, []
        return self.batch_processor.index_documents(documents=documents)

    def query_by_doc_names(self, doc_names: list[str], fields: list[str] | None = None) -> list[dict[str, Any]]:
        """Query documents by document name."""
        if not self.batch_processor:
            return []
        return self.batch_processor.query_by_doc_names(
            doc_names=doc_names,
            fields=fields,
            index_dimension=self._index_dimension,
        )

    def delete_documents_by_ids(self, doc_ids: list[str]) -> tuple[int, int]:
        """Delete document chunks by their primary keys."""
        if not self.batch_processor:
            return 0, 0
        return self.batch_processor.delete_documents_by_ids(doc_ids=doc_ids)

    def get_document_count(self) -> int:
        """Return vector count in the configured Pinecone namespace."""
        return self.batch_processor.get_document_count() if self.batch_processor else 0

    def get_chunk_ids_for_documents(self, doc_ids: list[str]) -> dict[str, set[str]]:
        """Retrieve existing chunk PKs for the given file IDs."""
        if not self.batch_processor:
            return {}
        return self.batch_processor.get_chunk_ids_for_documents(
            doc_ids=doc_ids,
            index_dimension=self._index_dimension,
        )

    def detect_vector_dimension(self, *, table: pa.Table, column_name: str | None = None) -> int | None:
        """Detect vector dimension from embeddings table column."""
        col = column_name or self.embeddings_column
        return detect_vector_dimension(table=table, embeddings_column=col)

    def detect_all_vector_dimensions(self, table: pa.Table, *, vector_columns: list[str]) -> dict[str, int]:
        """Detect dimensions for all specified vector columns."""
        return detect_all_vector_dimensions(table=table, vector_columns=vector_columns)

    def generate_chunk_pk(self, *, file_id: str, chunk_index: int, chunk_content: str) -> str:
        """Generate a positional primary key for a chunk."""
        _ = chunk_content
        return generate_positional_pk(file_id=file_id, chunk_index=chunk_index)

    def close(self) -> None:
        """Release the Pinecone client connection."""
        if self.client_manager:
            self.client_manager.close()

    @staticmethod
    def _drop_acl_mappings(
        *,
        feature_mappings: list[dict[str, str]],
        available_features: dict[str, Any],
    ) -> tuple[list[dict[str, str]], str | None]:
        """Remove allowed_users mappings (Pinecone has no ACL) and return a notice if applicable."""
        kept = [
            entry
            for entry in feature_mappings
            if entry.get(OperatorConstants.Misc.FEATURE_NAME, entry.get("feature_name")) != "allowed_users"
        ]
        if len(kept) != len(feature_mappings):
            return kept, (
                "Access control (allowed_users) is not supported by Pinecone; the allowed_users mapping has been dropped"
            )
        if "allowed_users" in available_features:
            return kept, (
                "Access control (allowed_users) is available upstream but is not supported by Pinecone; "
                "ACL checks will not be enforced"
            )
        return kept, None

    def _mapping_problems(self) -> tuple[list[str], list[str]]:
        """Collect blocking configuration/mapping problems and non-blocking warnings."""
        errors: list[str] = []
        warnings: list[str] = []

        if self.add_sparse_vector:
            errors.append("Sparse vectors (add_sparse_vector=True) are not supported by Pinecone")

        dense_cols = [
            name
            for name, meta in self.available_features.items()
            if isinstance(meta, dict)
            and meta.get(OperatorConstants.Misc.TYPE) == OperatorConstants.Types.TYPE_VECTOR
            and meta.get(OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB, False)
        ]
        if len(dense_cols) > 1:
            errors.append(
                f"Pinecone supports exactly one dense vector column, but found {len(dense_cols)}: "
                f"{', '.join(sorted(dense_cols))}"
            )

        if self._spec_type == SPEC_POD:
            has_id_mapping = any(
                entry.get(OperatorConstants.Misc.FEATURE_NAME, entry.get("feature_name"))
                == OperatorConstants.Columns.ID
                and bool(
                    (
                        entry.get(
                            OperatorConstants.Misc.MAPPED_COLUMN_NAME,
                            entry.get("collection_column", entry.get("mapped_column_name")),
                        )
                        or ""
                    ).strip()
                )
                for entry in self.feature_mappings
            )
            if not has_id_mapping:
                errors.append("An 'id' feature mapping is required for stale chunk lookup on Pinecone pod indexes")

        if self._schema_template_path_set:
            warnings.append(
                "schema_template_path is OpenSearch-specific and is not supported by Pinecone; it is ignored"
            )
        if self._acl_notice:
            warnings.append(self._acl_notice)

        return errors, warnings

    def _raise_on_mapping_errors(self) -> None:
        """Safety net for runs that skip validation: fail before anything is written."""
        mapping_errors, _ = self._mapping_problems()
        if mapping_errors:
            raise DocpipeException(
                message="; ".join(mapping_errors),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )
