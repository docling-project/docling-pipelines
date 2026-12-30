# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""SingleStore vector store adapter.

This adapter implements the VectorStorePort interface for SingleStore.
"""

from typing import Any

import pyarrow as pa
from pydantic import BaseModel, ValidationError

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.factories.vector_store_factory import register_vector_store
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.batch_processor import SingleStoreBatchProcessor
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.client import SingleStoreClient
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.config import (
    ADAPTER_NAME,
    SingleStoreConfig,
)
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.index_manager import (
    SingleStoreIndexManager,
    validate_column_names,
    validate_primary_key_mapping,
)
from docpipe.core.operators.vectordb.ports.outbound.vector_store import VectorStorePort
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.integrations.secrets.secret_value import reveal_value
from docpipe.utils.infrastructure.exception_sanitizer import format_pydantic_errors
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.operators.vectordb_utils import (
    detect_all_vector_dimensions,
    detect_vector_dimension,
    feature_mapping_items,
    generate_positional_pk,
    is_binary_vector_feature,
)

logger = get_logger()

_PK = OperatorConstants.VectorDB.DEFAULT_PRIMARY_KEY_FIELD
_SPARSE_FEATURE = OperatorConstants.Columns.SPARSE_EMBEDDINGS_COLUMN_DEFAULT


@register_vector_store
class SingleStoreAdapter(VectorStorePort):
    """Adapter for the SingleStore database.

    Wraps SingleStoreClient, SingleStoreIndexManager, and SingleStoreBatchProcessor to satisfy VectorStorePort.
    """

    ADAPTER_NAME = ADAPTER_NAME
    ADAPTER_DISPLAY_NAME = "SingleStore"

    def __init__(self, **adapter_config: Any) -> None:
        # Light construction (same as the OpenSearch, Milvus and Weaviate adapters): read keys, parse
        # provider_config, connect and build the managers. Mapping validation lives in validate_configuration().
        adapter_config = reveal_value(adapter_config)
        self.table_name: str = adapter_config.get("table_name", "")
        self.embeddings_column = adapter_config.get(
            OperatorConstants.Columns.EMBEDDINGS_COLUMN,
            OperatorConstants.Columns.EMBEDDINGS_COLUMN_DEFAULT,
        )
        self.add_sparse_vector = adapter_config.get(
            OperatorConstants.VectorDB.ADD_SPARSE_VECTOR,
            OperatorConstants.VectorDB.ADD_SPARSE_VECTOR_DEFAULT,
        )
        self.doc_column: str = adapter_config.get(
            OperatorConstants.Columns.DOC_COLUMN,
            OperatorConstants.Columns.DOC_COLUMN_DEFAULT,
        )
        self.doc_id_column: str = adapter_config.get(
            OperatorConstants.Columns.DOC_ID_COLUMN,
            OperatorConstants.Columns.DOC_ID_HASH_DEFAULT,
        )
        self.available_features: dict[str, Any] = adapter_config.get(OperatorConstants.Config.AVAILABLE_FEATURES, {})
        self._schema_template_path_set = bool(adapter_config.get("schema_template_path"))
        self.feature_mappings, self._acl_notice = self._drop_acl_mappings(
            feature_mappings=adapter_config.get(OperatorConstants.Config.FEATURE_MAPPINGS, []),
            available_features=self.available_features,
        )
        self.client_manager: SingleStoreClient | None = None
        self.index_manager: SingleStoreIndexManager | None = None
        self.batch_processor: SingleStoreBatchProcessor | None = None

        validating_flow = bool(adapter_config.get(DocpipeConstants.VALIDATING_FLOW, False))
        try:
            config_model = SingleStoreConfig.model_validate(adapter_config)
        except ValidationError as exc:
            if validating_flow:
                # validate() reports the same problems field by field; do not open a connection for them.
                logger.info("SingleStore configuration is invalid; skipping the connection during flow validation")
                return
            # from None: the pydantic error text carries the offending input values (possibly credentials).
            raise DocpipeException(
                message="; ".join(format_pydantic_errors(exc=exc)),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            ) from None

        self.table_name = config_model.table_name

        if self._schema_template_path_set:
            logger.warning(
                "schema_template_path is OpenSearch-specific and is not supported by SingleStore; it will be ignored"
            )
        if self._acl_notice:
            logger.warning(self._acl_notice)

        # Flow validation replaces vault:// credentials with a placeholder that the server would reject
        if validating_flow and config_model.password == DocpipeConstants.VAULT_PLACEHOLDER:
            logger.info("Deferring SingleStore connection during flow validation due to Vault credential placeholder")
            return

        self.client_manager = SingleStoreClient(
            host=config_model.host,
            port=config_model.port,
            user=config_model.user,
            password=config_model.password,
            database=config_model.database,
            ssl_mode=config_model.ssl_mode,
            ssl_ca=config_model.ssl_ca,
            timeout_connect=config_model.timeout_connect,
            timeout_query=config_model.timeout_query,
        )
        self.client_manager.connect()

        try:
            secrets = self.client_manager.resolved_secrets
            self.index_manager = SingleStoreIndexManager(
                client=self.client_manager,
                database=config_model.database,
                table_name=config_model.table_name,
                index_type=config_model.index_type,
                distance_metric=config_model.distance_metric,
                add_sparse_vector=self.add_sparse_vector,
                feature_mappings=self.feature_mappings,
                available_features=self.available_features,
                doc_column=self.doc_column,
            )
            self.batch_processor = SingleStoreBatchProcessor(
                client=self.client_manager,
                table_name=config_model.table_name,
                batch_size=config_model.batch_size,
                available_features=self.available_features,
                feature_mappings=self.feature_mappings,
                embeddings_column=self.embeddings_column,
                doc_id_column=self.doc_id_column,
                secrets=secrets,
            )
        except Exception:
            self.client_manager.close()
            raise

    @staticmethod
    def get_config_schema() -> type[BaseModel]:
        """Return the Pydantic config model class for SingleStore."""
        return SingleStoreConfig

    @staticmethod
    def validate_vector_feature_types(*, feature_types: dict[str, str | None]) -> None:
        """Reject binary vector features, which SingleStore stores no vector for.

        Args:
            feature_types: Mapping of input feature name to its propagated feature type.

        Raises:
            DocpipeException: An upstream operator emits a binary vector feature.
        """
        binary_features = sorted(
            name for name, ftype in feature_types.items() if is_binary_vector_feature(feature_config={"type": ftype})
        )
        if binary_features:
            raise DocpipeException(
                message=(
                    f"SingleStore Error: Binary vector features are not supported (found: {', '.join(binary_features)}). "
                    "Remove 'quantization' from the embeddings operator or use a provider that supports binary vectors "
                    "(e.g. Milvus)."
                ),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

    def validate_configuration(self, *, errors: list[str], warnings: list[str]) -> None:
        """Report mapping problems (primary key, column names, sparse content) to operator validation."""
        mapping_errors, mapping_warnings = self._mapping_problems()
        errors.extend(mapping_errors)
        warnings.extend(mapping_warnings)

    def create_index(self, *, dimension_mapping: dict[str, int]) -> None:
        """Create the SingleStore table, or validate it when it already exists."""
        self._raise_on_mapping_errors()
        if self.index_manager:
            self.index_manager.create_table(dimension_mapping=dimension_mapping)

    def validate_existing_schema(self, *, dimension_mapping: dict[str, int]) -> None:
        """Validate the existing SingleStore table against the runtime schema."""
        self._raise_on_mapping_errors()
        if self.index_manager:
            self.index_manager.validate_existing_table(dimension_mapping=dimension_mapping)

    def index_exists(self) -> bool:
        """Check if the SingleStore table exists."""
        return self.index_manager.table_exists() if self.index_manager else False

    def index_documents(
        self,
        documents: list[tuple[str, dict[str, Any]]],
    ) -> tuple[int, list[dict[str, Any]]]:
        """Upsert a batch of documents into the SingleStore table."""
        if not self.batch_processor:
            return 0, []
        batches, preparation_failures = self.batch_processor.create_batches(documents=documents)
        success_count, write_failures = self.batch_processor.process_batches(batches=batches)
        return success_count, [*preparation_failures, *write_failures]

    def delete_documents_by_ids(self, doc_ids: list[str]) -> tuple[int, int]:
        """Delete chunks by their primary keys."""
        return self.batch_processor.delete_documents_by_ids(chunk_pks=doc_ids) if self.batch_processor else (0, 0)

    def get_document_count(self) -> int:
        """Get the total row count of the SingleStore table."""
        return self.batch_processor.get_document_count() if self.batch_processor else 0

    def get_chunk_ids_for_documents(self, doc_ids: list[str]) -> dict[str, set[str]]:
        """Retrieve chunk primary keys for given document file IDs."""
        if not self.batch_processor:
            return {}
        res = self.batch_processor.get_chunk_ids_for_documents(file_ids=doc_ids)
        return {k: set(v) for k, v in res.items()}

    def query_by_doc_names(
        self,
        doc_names: list[str],
        fields: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Query document columns by document names."""
        return (
            self.batch_processor.query_by_doc_names(doc_names=doc_names, fields=fields) if self.batch_processor else []
        )

    def detect_vector_dimension(
        self,
        *,
        table: pa.Table,
        column_name: str | None = None,
    ) -> int | None:
        """Detect vector dimension from embeddings table column."""
        col = column_name or self.embeddings_column
        return detect_vector_dimension(table=table, embeddings_column=col)

    def detect_all_vector_dimensions(
        self,
        table: pa.Table,
        *,
        vector_columns: list[str],
    ) -> dict[str, int]:
        """Detect dimensions for all specified vector columns."""
        return detect_all_vector_dimensions(table=table, vector_columns=vector_columns)

    def generate_chunk_pk(self, *, file_id: str, chunk_index: int, chunk_content: str) -> str:
        """Generate positional primary key from file identity and chunk index (content is unused)."""
        return generate_positional_pk(file_id=file_id, chunk_index=chunk_index)

    def refresh_index(self) -> None:
        """Refresh index (no-op in SingleStore)."""
        logger.debug("SingleStore writes are visible immediately; refresh_index is a no-op")

    def close(self) -> None:
        """Close the connection to SingleStore idempotently."""
        if self.client_manager is not None:
            self.client_manager.close()

    @staticmethod
    def _drop_acl_mappings(
        *,
        feature_mappings: list[dict[str, str]],
        available_features: dict[str, Any],
    ) -> tuple[list[dict[str, str]], str | None]:
        """Remove the allowed_users mapping (SingleStore has no ACL) and return a notice describing what was ignored."""
        kept = [
            entry
            for entry in feature_mappings
            if entry.get(OperatorConstants.Misc.FEATURE_NAME, entry.get("feature_name")) != "allowed_users"
        ]
        if len(kept) != len(feature_mappings):
            return kept, (
                "Access control (allowed_users) is not supported by SingleStore; "
                "the allowed_users mapping has been dropped"
            )
        if "allowed_users" in available_features:
            return kept, (
                "Access control (allowed_users) is available upstream but is not supported by SingleStore; "
                "ACL checks will not be enforced"
            )
        return kept, None

    def _mapping_problems(self) -> tuple[list[str], list[str]]:
        """Collect blocking mapping problems and notices without raising."""
        errors: list[str] = []
        warnings: list[str] = []

        if self.add_sparse_vector:
            has_content_mapping = any(
                SingleStoreIndexManager.is_content_mapping(
                    feature_name=feature_name, column_name=column_name, doc_column=self.doc_column
                )
                for feature_name, column_name in feature_mapping_items(self.feature_mappings)
            )
            if not has_content_mapping:
                errors.append("A mapping for the content feature is required when add_sparse_vector is true")

        # A row without a feature name writes nothing, so it must not count toward the column names.
        column_names = [
            column_name
            for feature_name, column_name in feature_mapping_items(self.feature_mappings)
            if feature_name.strip() and column_name and feature_name != _SPARSE_FEATURE
        ]
        try:
            validate_primary_key_mapping(feature_mappings=self.feature_mappings)
        except DocpipeException as exc:
            errors.append(str(exc))
        try:
            validate_column_names(column_names=column_names)
        except DocpipeException as exc:
            errors.append(str(exc))

        if self._schema_template_path_set:
            warnings.append(
                "schema_template_path is OpenSearch-specific and is not supported by SingleStore; it is ignored"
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
