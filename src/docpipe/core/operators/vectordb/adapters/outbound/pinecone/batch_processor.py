# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pinecone Batch Processor for document preparation, byte-aware upserts, stale chunk lookup, and deletion."""

import hashlib
import json
import math
from typing import Any

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.client import (
    PineconeClient,
    redact_secrets,
    to_docpipe_exception,
)
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.constants import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_SPEC_TYPE,
    DELETE_BATCH_SIZE,
    METADATA_MAX_BYTES,
    QUERY_FILTER_GROUP_SIZE,
    QUERY_TOP_K_MAX,
    SPEC_POD,
    UPSERT_REQUEST_MAX_BYTES,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.operators.vectordb_utils import build_mapping_dict

logger = get_logger()


class PineconeBatchProcessor:
    """Manages chunk preparation, metadata serialization, byte-aware batching, upserts, queries, and deletions."""

    def __init__(
        self,
        *,
        client_manager: PineconeClient,
        index_name: str,
        namespace: str = "",
        spec_type: str = DEFAULT_SPEC_TYPE,
        batch_size: int = DEFAULT_BATCH_SIZE,
        available_features: dict[str, Any] | None = None,
        feature_mappings: list[dict[str, str]] | None = None,
        embeddings_column: str = OperatorConstants.Columns.EMBEDDINGS_COLUMN_DEFAULT,
        secrets: list[str] | None = None,
    ) -> None:
        self.client_manager = client_manager
        self.index_name = index_name
        self.namespace = namespace
        self.spec_type = spec_type
        self.batch_size = batch_size
        self.available_features = available_features or {}
        self.feature_mappings = feature_mappings or []
        self._mapping_dict = build_mapping_dict(mappings=self.feature_mappings)
        self.embeddings_column = embeddings_column
        self.secrets = [s for s in (secrets or []) if s]

    @staticmethod
    def _serialize_metadata_value(*, value: Any) -> str | int | float | bool | list[str] | None:
        """Convert a metadata value to a Pinecone-supported type (str, int, float, bool, list[str])."""
        if value is None:
            return None
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            if math.isnan(value) or math.isinf(value):
                return None
            return value
        if isinstance(value, str):
            return value
        if isinstance(value, (list, tuple)):
            items = list(value)
            if all(isinstance(item, str) for item in items):
                return items
            return json.dumps(items, separators=(",", ":"), default=str)
        return json.dumps(value, separators=(",", ":"), default=str)

    @staticmethod
    def _to_float_vector(*, value: Any) -> list[float] | None:
        """Convert a vector value (list, tuple, numpy array, pyarrow scalar) to list[float]."""
        if value is None:
            return None
        if hasattr(value, "tolist"):
            value = value.tolist()
        if isinstance(value, (list, tuple)):
            return [float(x) for x in value]
        return None

    @staticmethod
    def _build_dummy_vector(*, dimension: int) -> list[float]:
        """Build a non-zero unit-like dummy vector suitable for cosine/dotproduct/euclidean metadata-filter queries."""
        if dimension <= 0:
            return [1.0]
        vec = [0.0] * dimension
        vec[0] = 1.0
        return vec

    @staticmethod
    def _failed_item(*, chunk_pk: str, reason: str) -> dict[str, Any]:
        """Format a failed item using the standard OpenSearch/Weaviate shape."""
        return {"index": {"_id": chunk_pk, "error": {"reason": reason}}}

    def prepare_document(self, *, row_data: dict[str, Any]) -> tuple[dict[str, Any], list[float] | None]:
        """Prepare strictly typed Pinecone metadata and dense vector from raw row data."""
        metadata: dict[str, Any] = {}
        dense_vector: list[float] | None = None

        for entry in self.feature_mappings:
            feature_name = entry.get(OperatorConstants.Misc.FEATURE_NAME, entry.get("feature_name"))
            mapped_name = entry.get(
                OperatorConstants.Misc.MAPPED_COLUMN_NAME,
                entry.get("collection_column", entry.get("mapped_column_name")),
            )
            if not feature_name or not mapped_name:
                continue

            value = row_data.get(feature_name)
            if value is None:
                continue

            feature_config: dict[str, Any] = self.available_features.get(feature_name, {})
            if isinstance(feature_config, dict) and not feature_config.get(
                OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB, True
            ):
                continue

            if isinstance(value, (bytes, bytearray)):
                continue

            feature_type = feature_config.get("type", "text") if isinstance(feature_config, dict) else "text"
            if feature_type == OperatorConstants.Types.TYPE_VECTOR or feature_name == self.embeddings_column:
                if dense_vector is not None:
                    raise DocpipeException(
                        message=(
                            "Pinecone supports only one dense vector column per index; "
                            f"found multiple vector mappings including '{feature_name}'"
                        ),
                        status_code=400,
                        error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
                    )
                dense_vector = self._to_float_vector(value=value)
                continue

            serialized = self._serialize_metadata_value(value=value)
            if serialized is not None:
                metadata[mapped_name] = serialized

        if dense_vector is None and self.embeddings_column in row_data:
            dense_vector = self._to_float_vector(value=row_data.get(self.embeddings_column))

        return metadata, dense_vector

    def index_documents(self, *, documents: list[tuple[str, dict[str, Any]]]) -> tuple[int, list[dict[str, Any]]]:
        """Prepare, validate sizes, split into byte-aware batches, and upsert documents to Pinecone."""
        if not documents:
            return 0, []

        failed_items: list[dict[str, Any]] = []
        prepared: list[tuple[str, dict[str, Any], int]] = []

        for chunk_pk, row_data in documents:
            metadata, dense_vector = self.prepare_document(row_data=row_data)
            if dense_vector is None:
                failed_items.append(self._failed_item(chunk_pk=chunk_pk, reason="Missing dense vector for chunk"))
                continue

            meta_bytes = len(json.dumps(metadata, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
            if meta_bytes > METADATA_MAX_BYTES:
                logger.warning(
                    "Rejecting chunk '%s': metadata size %d bytes exceeds Pinecone limit of %d bytes",
                    chunk_pk,
                    meta_bytes,
                    METADATA_MAX_BYTES,
                )
                failed_items.append(
                    self._failed_item(
                        chunk_pk=chunk_pk,
                        reason=f"metadata size {meta_bytes} bytes exceeds Pinecone limit of {METADATA_MAX_BYTES} bytes",
                    )
                )
                continue

            vector_obj: dict[str, Any] = {
                "id": chunk_pk,
                "values": dense_vector,
                "metadata": metadata,
            }
            vec_bytes = len(json.dumps(vector_obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
            if vec_bytes > UPSERT_REQUEST_MAX_BYTES:
                logger.warning(
                    "Rejecting chunk '%s': vector payload size %d bytes exceeds Pinecone request limit of %d bytes",
                    chunk_pk,
                    vec_bytes,
                    UPSERT_REQUEST_MAX_BYTES,
                )
                failed_items.append(
                    self._failed_item(
                        chunk_pk=chunk_pk,
                        reason=(
                            f"vector payload size {vec_bytes} bytes exceeds Pinecone request limit "
                            f"of {UPSERT_REQUEST_MAX_BYTES} bytes"
                        ),
                    )
                )
                continue

            prepared.append((chunk_pk, vector_obj, vec_bytes))

        if not prepared:
            return 0, failed_items

        batches = self._split_into_batches(prepared=prepared)
        index = self.client_manager.get_index(index_name=self.index_name)
        success_count = 0

        for batch in batches:
            vectors = [vec_obj for _, vec_obj, _ in batch]
            try:
                index.upsert(vectors=vectors, namespace=self.namespace)
                success_count += len(batch)
            except Exception as exc:
                reason = redact_secrets(text=str(exc), secrets=self.secrets)
                logger.warning(
                    "Pinecone upsert batch of %d vectors failed: %s",
                    len(batch),
                    reason,
                )
                for chunk_pk, _, _ in batch:
                    failed_items.append(self._failed_item(chunk_pk=chunk_pk, reason=reason))

        return success_count, failed_items

    def _split_into_batches(
        self,
        *,
        prepared: list[tuple[str, dict[str, Any], int]],
    ) -> list[list[tuple[str, dict[str, Any], int]]]:
        """Split prepared vectors into batches bounded by batch_size and UPSERT_REQUEST_MAX_BYTES."""
        batches: list[list[tuple[str, dict[str, Any], int]]] = []
        current_batch: list[tuple[str, dict[str, Any], int]] = []
        current_bytes = 0

        for item in prepared:
            _, _, vec_bytes = item
            if current_batch and (
                len(current_batch) >= self.batch_size or current_bytes + vec_bytes > UPSERT_REQUEST_MAX_BYTES
            ):
                batches.append(current_batch)
                current_batch = []
                current_bytes = 0
            current_batch.append(item)
            current_bytes += vec_bytes

        if current_batch:
            batches.append(current_batch)
        return batches

    def get_chunk_ids_for_documents(
        self,
        *,
        doc_ids: list[str],
        index_dimension: int | None = None,
    ) -> dict[str, set[str]]:
        """Retrieve existing chunk PKs for the given file IDs (mapped ``id`` feature values)."""
        if not doc_ids:
            return {}

        index = self.client_manager.get_index(index_name=self.index_name)
        if self.spec_type == SPEC_POD:
            return self._get_chunk_ids_pod(index=index, doc_ids=doc_ids, index_dimension=index_dimension)
        return self._get_chunk_ids_serverless(index=index, doc_ids=doc_ids)

    def _get_chunk_ids_serverless(self, *, index: Any, doc_ids: list[str]) -> dict[str, set[str]]:
        """Retrieve chunk IDs on serverless indexes using index.list(prefix=...)."""
        result: dict[str, set[str]] = {}
        try:
            for file_id in doc_ids:
                prefix = f"{hashlib.sha3_512(file_id.encode('utf-8')).hexdigest()}_chunk_"
                chunk_ids: set[str] = set()
                for page in index.list(prefix=prefix, namespace=self.namespace):
                    if isinstance(page, str):
                        chunk_ids.add(page)
                    elif isinstance(page, (list, tuple, set)):
                        chunk_ids.update(str(pk) for pk in page)
                    else:
                        vec_ids = getattr(page, "vectors", None)
                        if vec_ids:
                            chunk_ids.update(str(getattr(v, "id", v)) for v in vec_ids)
                if chunk_ids:
                    result[file_id] = chunk_ids
        except Exception as exc:
            raise to_docpipe_exception(
                exc=exc,
                operation="Failed to list chunk IDs from Pinecone",
                secrets=self.secrets,
            ) from None
        return result

    def _get_chunk_ids_pod(
        self,
        *,
        index: Any,
        doc_ids: list[str],
        index_dimension: int | None = None,
    ) -> dict[str, set[str]]:
        """Retrieve chunk IDs on pod indexes using metadata-filter queries (index.list is unsupported on pods)."""
        id_column = self._mapping_dict.get(
            OperatorConstants.Columns.ID,
            OperatorConstants.VectorDB.DEFAULT_DOCUMENT_ID_FIELD,
        )
        dim = self._resolve_index_dimension(index=index, index_dimension=index_dimension)
        dummy_vec = self._build_dummy_vector(dimension=dim)
        prefix_to_file_id = {f"{hashlib.sha3_512(fid.encode('utf-8')).hexdigest()}_chunk_": fid for fid in doc_ids}
        result: dict[str, set[str]] = {}

        try:
            for i in range(0, len(doc_ids), QUERY_FILTER_GROUP_SIZE):
                group = doc_ids[i : i + QUERY_FILTER_GROUP_SIZE]
                response = index.query(
                    vector=dummy_vec,
                    top_k=QUERY_TOP_K_MAX,
                    include_values=False,
                    include_metadata=False,
                    namespace=self.namespace,
                    filter={id_column: {"$in": group}},
                )
                matches = (
                    response.get("matches", []) if isinstance(response, dict) else getattr(response, "matches", [])
                )
                if len(matches) >= QUERY_TOP_K_MAX:
                    logger.warning(
                        "Pinecone pod stale-chunk query returned %d matches (top_k limit); "
                        "stale-chunk cleanup may be incomplete for this group",
                        QUERY_TOP_K_MAX,
                    )
                for match in matches:
                    pk = match.get("id") if isinstance(match, dict) else getattr(match, "id", None)
                    if not pk:
                        continue
                    prefix = f"{pk.split('_chunk_')[0]}_chunk_" if "_chunk_" in pk else pk
                    matched_fid = prefix_to_file_id.get(prefix)
                    if matched_fid is not None:
                        result.setdefault(matched_fid, set()).add(pk)
        except Exception as exc:
            raise to_docpipe_exception(
                exc=exc,
                operation="Failed to query chunk IDs from Pinecone pod index",
                secrets=self.secrets,
            ) from None

        return result

    def delete_documents_by_ids(self, *, doc_ids: list[str]) -> tuple[int, int]:
        """Delete chunk IDs from the configured Pinecone namespace in batches of 500."""
        if not doc_ids:
            return 0, 0

        index = self.client_manager.get_index(index_name=self.index_name)
        success_count = 0
        failed_count = 0

        for i in range(0, len(doc_ids), DELETE_BATCH_SIZE):
            batch = doc_ids[i : i + DELETE_BATCH_SIZE]
            try:
                index.delete(ids=batch, namespace=self.namespace)
                success_count += len(batch)
            except Exception as exc:
                logger.warning(
                    "Pinecone delete batch of %d IDs failed: %s",
                    len(batch),
                    redact_secrets(text=str(exc), secrets=self.secrets),
                )
                failed_count += len(batch)

        return success_count, failed_count

    def query_by_doc_names(
        self,
        *,
        doc_names: list[str],
        fields: list[str] | None = None,
        index_dimension: int | None = None,
    ) -> list[dict[str, Any]]:
        """Query documents by name using metadata-filter queries."""
        if not doc_names:
            return []

        name_column = self._mapping_dict.get(
            OperatorConstants.Columns.NAME,
            OperatorConstants.VectorDB.DEFAULT_DOCUMENT_NAME_FIELD,
        )
        index = self.client_manager.get_index(index_name=self.index_name)
        dim = self._resolve_index_dimension(index=index, index_dimension=index_dimension)
        dummy_vec = self._build_dummy_vector(dimension=dim)
        results: list[dict[str, Any]] = []

        try:
            for i in range(0, len(doc_names), QUERY_FILTER_GROUP_SIZE):
                group = doc_names[i : i + QUERY_FILTER_GROUP_SIZE]
                response = index.query(
                    vector=dummy_vec,
                    top_k=QUERY_TOP_K_MAX,
                    include_values=False,
                    include_metadata=True,
                    namespace=self.namespace,
                    filter={name_column: {"$in": group}},
                )
                matches = (
                    response.get("matches", []) if isinstance(response, dict) else getattr(response, "matches", [])
                )
                if len(matches) >= QUERY_TOP_K_MAX:
                    logger.warning(
                        "Pinecone query_by_doc_names returned %d matches (top_k limit); results may be truncated",
                        QUERY_TOP_K_MAX,
                    )
                for match in matches:
                    meta = (
                        match.get("metadata", {}) if isinstance(match, dict) else getattr(match, "metadata", {}) or {}
                    )
                    record = dict(meta)
                    if fields is not None:
                        record = {k: record[k] for k in fields if k in record}
                    results.append(record)
        except Exception as exc:
            raise to_docpipe_exception(
                exc=exc,
                operation="Failed to query Pinecone by document names",
                secrets=self.secrets,
            ) from None

        return results

    def get_document_count(self) -> int:
        """Return the vector count scoped to the configured Pinecone namespace."""
        index = self.client_manager.get_index(index_name=self.index_name)
        try:
            stats = index.describe_index_stats()
        except Exception as exc:
            raise to_docpipe_exception(
                exc=exc,
                operation="Failed to retrieve Pinecone index stats",
                secrets=self.secrets,
            ) from None

        namespaces = stats.get("namespaces", {}) if isinstance(stats, dict) else getattr(stats, "namespaces", {}) or {}
        ns_entry = namespaces.get(self.namespace)
        if ns_entry is None:
            return 0
        count = ns_entry.get("vector_count", 0) if isinstance(ns_entry, dict) else getattr(ns_entry, "vector_count", 0)
        return int(count or 0)

    def _resolve_index_dimension(self, *, index: Any, index_dimension: int | None) -> int:
        """Return index dimension from caller or describe_index_stats()."""
        if index_dimension is not None and index_dimension > 0:
            return index_dimension
        stats = index.describe_index_stats()
        dim = stats.get("dimension") if isinstance(stats, dict) else getattr(stats, "dimension", None)
        if dim:
            return int(dim)
        logger.warning(
            "Pinecone describe_index_stats() did not return dimension for index '%s'; "
            "falling back to default dimension %d",
            self.index_name,
            OperatorConstants.VectorDB.DEFAULT_VECTOR_DIMENSION,
        )
        return OperatorConstants.VectorDB.DEFAULT_VECTOR_DIMENSION
