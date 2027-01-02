# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Record mapping, writes, stale-chunk lookup and queries for the Chroma vector store adapter."""

import hashlib
import json
import math
import random
import re
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import partial
from itertools import batched
from typing import Any

import numpy as np

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.chroma.client import (
    FailureKind,
    classify_failure,
    describe_failure,
    to_docpipe_exception,
)
from docpipe.core.operators.vectordb.adapters.outbound.chroma.client_pool import ChromaLease
from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import CONNECTION_CLOUD, ChromaConfig
from docpipe.core.operators.vectordb.adapters.outbound.chroma.constants import (
    CLOUD_MAX_RECORDS_PER_REQUEST,
    CONSECUTIVE_REJECTION_LIMIT,
    DEFAULT_NAME_COLUMN,
    FILE_KEY_FIELD,
    FILE_KEYS_PER_LOOKUP,
    MAX_ATTEMPTS,
    MAX_REQUEST_BYTES,
    RETRY_BASE_DELAY_SECONDS,
    SERVER_PAGE_SIZE,
)
from docpipe.core.operators.vectordb.adapters.outbound.chroma.index_manager import ChromaIndexManager
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_CONTENT = OperatorConstants.Columns.DOC_COLUMN_DEFAULT
_ID = OperatorConstants.Columns.ID
_CHUNK_PK_RE = re.compile(r"([0-9a-f]{64})_chunk_\d+")
_INT64_LIMIT = 2**63


def file_key(identity: str) -> str:
    """Return the key that ties records to their document. It is also the prefix of chunk IDs."""
    return hashlib.sha256(identity.encode()).hexdigest()


def chunk_pk(*, file_id: str, chunk_index: int) -> str:
    """Return the record ID of a chunk.

    SHA-256 rather than the shared SHA3-512 helper, whose keys exceed Chroma Cloud's 128-byte ID limit.
    """
    return f"{file_key(file_id)}_chunk_{chunk_index}"


def _to_json_value(value: Any) -> Any:
    """Convert a nested value to one that JSON can hold. NaN and infinity become null."""
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, dict):
        return {str(key): _to_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_json_value(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value if value is None or isinstance(value, (str, bool, int, float)) else str(value)


def to_metadata_value(value: Any) -> Any:
    """Convert a feature value to a type that Chroma stores. None clears the stored value."""
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, dict):
        return json.dumps(_to_json_value(value), ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        if not value:
            return None  # Chroma rejects empty lists
        items = [item.item() if isinstance(item, np.generic) else item for item in value]
        kinds = {type(item) for item in items}
        if (
            len(kinds) == 1
            and kinds <= {str, bool, int, float}
            and [to_metadata_value(item) for item in items] == items
        ):
            return items
        return json.dumps(_to_json_value(items), ensure_ascii=False)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int) and -_INT64_LIMIT <= value < _INT64_LIMIT:
        return value
    return str(value)


@dataclass(slots=True)
class _Record:
    """One Chroma record, ready to send."""

    pk: str
    embedding: np.ndarray
    metadata: dict[str, Any]
    document: str
    size: int


@dataclass(slots=True)
class _WriteRun:
    """Outcome of one index_documents call. ``copies`` counts how many input chunks share an ID."""

    copies: Counter[str]
    succeeded: int = 0
    failures: list[dict[str, Any]] = field(default_factory=list)
    settled: set[str] = field(default_factory=set)
    rejected_in_a_row: int = 0
    stop_reason: str | None = None

    def succeed(self, records: list[_Record]) -> None:
        """Count records as indexed."""
        self.rejected_in_a_row = 0
        for record in records:
            self.settled.add(record.pk)
            self.succeeded += self.copies[record.pk]

    def fail(self, *, pk: str, reason: str) -> None:
        """Count a record as failed, in the shape the operator reads."""
        self.settled.add(pk)
        self.failures.extend({"index": {"_id": pk, "error": {"reason": reason}}} for _ in range(self.copies[pk]))


class ChromaBatchProcessor:
    """Writes chunks to a collection and finds the ones a document already has."""

    def __init__(
        self,
        *,
        lease: ChromaLease,
        index_manager: ChromaIndexManager,
        config: ChromaConfig,
    ) -> None:
        self._lease = lease
        self._index_manager = index_manager
        self._config = config
        self._vector_feature = config.vector_feature
        self._metadata_columns = config.metadata_columns
        self._store_text = config.store_text
        self._write_limit: int | None = None
        self.dimension: int | None = None

    @property
    def _page_size(self) -> int:
        """Return the number of records to read per request."""
        return CLOUD_MAX_RECORDS_PER_REQUEST if self._config.connection_type == CONNECTION_CLOUD else SERVER_PAGE_SIZE

    # --- Writes ---

    def index_documents(self, *, documents: list[tuple[str, dict[str, Any]]]) -> tuple[int, list[dict[str, Any]]]:
        """Upsert chunks and return (indexed chunks, failed items)."""
        if not documents:
            return 0, []
        collection = self._require_collection()
        run = _WriteRun(copies=Counter(pk for pk, _ in documents))
        for batch in self._iter_batches(documents=documents, run=run):
            self._write_isolating_failures(collection=collection, batch=batch, run=run)
            if run.stop_reason:
                logger.error("Stopped writing to Chroma: %s", run.stop_reason)
                for pk in [pk for pk in run.copies if pk not in run.settled]:
                    run.fail(pk=pk, reason=run.stop_reason)
                break
        return run.succeeded, run.failures

    def _iter_batches(self, *, documents: list[tuple[str, dict[str, Any]]], run: _WriteRun) -> Iterator[list[_Record]]:
        """Prepare records lazily and yield them in batches bounded by count and estimated size."""
        limit = self._records_per_write()
        # The SDK rejects a request that repeats an ID, so only the last chunk with an ID is sent.
        last_position = {pk: position for position, (pk, _) in enumerate(documents)}
        batch: list[_Record] = []
        batch_bytes = 0
        for position, (pk, row) in enumerate(documents):
            if last_position[pk] != position:
                continue
            record = self._prepare_record(pk=pk, row=row)
            if isinstance(record, str):
                run.fail(pk=pk, reason=record)
                continue
            if batch and (len(batch) >= limit or batch_bytes + record.size > MAX_REQUEST_BYTES):
                yield batch
                batch, batch_bytes = [], 0
            batch.append(record)
            batch_bytes += record.size
        if batch:
            yield batch

    def _prepare_record(self, *, pk: str, row: dict[str, Any]) -> _Record | str:
        """Map one chunk to a record, or return the reason it cannot be stored."""
        try:
            embedding = np.asarray(row.get(self._vector_feature), dtype=np.float32)
        except (TypeError, ValueError):
            return "The vector is missing or is not a list of numbers"
        if embedding.ndim != 1 or embedding.size == 0:
            return "The vector is missing or is not a list of numbers"
        if self.dimension is not None and embedding.size != self.dimension:
            return f"The vector has dimension {embedding.size}, expected {self.dimension}"
        if not np.isfinite(embedding).all():
            return "The vector contains a value that is not finite"

        metadata = {column: to_metadata_value(row.get(name)) for name, column in self._metadata_columns.items()}
        metadata[FILE_KEY_FIELD] = self._file_key_of(pk=pk, row=row)
        document = str(row.get(_CONTENT) or "") if self._store_text else ""
        # Vectors travel as base64 (4/3 of 4 bytes per value). Text is measured in UTF-8 bytes.
        values = [item for value in metadata.values() for item in (value if isinstance(value, list) else [value])]
        texts = [pk, document, *(str(value) for value in values)]
        size = embedding.size * 16 // 3 + sum(len(text.encode("utf-8", errors="replace")) for text in texts)
        return _Record(pk=pk, embedding=embedding, metadata=metadata, document=document, size=size)

    @staticmethod
    def _file_key_of(*, pk: str, row: dict[str, Any]) -> str:
        """Return the file key of a chunk. A row stored without chunks has its document ID as pk."""
        match = _CHUNK_PK_RE.fullmatch(pk)
        return match.group(1) if match else file_key(str(row.get(_ID) or pk))

    def _write_isolating_failures(self, *, collection: Any, batch: list[_Record], run: _WriteRun) -> None:
        """Write a batch, halving it while its content is rejected."""
        pending = [batch]
        while pending and run.stop_reason is None:
            part = pending.pop()
            error = self._attempt(partial(self._upsert, collection=collection, records=part))
            if error is None:
                run.succeed(part)
                continue
            kind = classify_failure(error)
            reason = describe_failure(exc=error, secrets=self._lease.secrets)
            if kind is FailureKind.REJECTED and len(part) > 1:
                middle = len(part) // 2
                pending += [part[middle:], part[:middle]]
            elif kind is FailureKind.REJECTED:
                run.fail(pk=part[0].pk, reason=reason)
                run.rejected_in_a_row += 1
                if run.rejected_in_a_row >= CONSECUTIVE_REJECTION_LIMIT:
                    run.stop_reason = reason
            elif kind is FailureKind.OTHER:
                for record in part:
                    run.fail(pk=record.pk, reason=reason)
            else:
                run.stop_reason = reason

    def _upsert(self, *, collection: Any, records: list[_Record]) -> None:
        """Send one upsert request."""
        collection.upsert(
            ids=[record.pk for record in records],
            embeddings=[record.embedding for record in records],
            metadatas=[record.metadata for record in records],
            # Always sent: an omitted document would keep the text of an earlier run.
            documents=[record.document for record in records],
        )

    def _attempt(self, action: Callable[[], Any]) -> Exception | None:
        """Run action, retrying temporary failures. Return the last error, or None on success.

        Every action is idempotent: writes are upserts by a fixed ID. Each attempt takes its own request slot,
        so none is held during a delay.
        """
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                self._lease.run(action)
                return None
            except Exception as exc:
                if attempt == MAX_ATTEMPTS or classify_failure(exc) is not FailureKind.TEMPORARY:
                    return exc
            delay = RETRY_BASE_DELAY_SECONDS * 2 ** (attempt - 1)
            time.sleep(delay * random.uniform(1.0, 1.5))  # nosec B311 - jitter, not cryptography
        return None

    def _records_per_write(self) -> int:
        """Return the record limit per write: the configured size, capped by the server and Chroma Cloud."""
        if self._write_limit is None:
            server_limit = self._request(
                lambda: self._lease.client.get_max_batch_size(), operation="Failed to read the Chroma limits"
            )
            self._write_limit = self._config.batch_size
            if server_limit and server_limit > 0:  # -1 when the server does not report one
                self._write_limit = min(self._write_limit, int(server_limit))
            if self._config.connection_type == CONNECTION_CLOUD:
                self._write_limit = min(self._write_limit, CLOUD_MAX_RECORDS_PER_REQUEST)
        return self._write_limit

    # --- Lookup, deletion and queries ---

    def get_chunk_ids_for_documents(self, *, file_ids: list[str]) -> dict[str, set[str]]:
        """Return the stored record IDs of each document, looking up many documents per request."""
        collection = self._index_manager.get_collection() if file_ids else None
        if collection is None:
            return {}
        file_by_key = {file_key(file_id): file_id for file_id in file_ids}
        found: dict[str, set[str]] = {}
        without_prefix: list[str] = []
        for keys in batched(file_by_key, FILE_KEYS_PER_LOOKUP):
            where = {FILE_KEY_FIELD: {"$in": list(keys)}}
            for page in self._iter_pages(collection=collection, where=where, include=[]):
                for pk in page["ids"]:
                    match = _CHUNK_PK_RE.fullmatch(pk)
                    if match and match.group(1) in file_by_key:
                        found.setdefault(file_by_key[match.group(1)], set()).add(pk)
                    else:
                        without_prefix.append(pk)
        # Rows stored without chunks are keyed by document ID, so only their metadata names the document.
        for pks in batched(without_prefix, self._page_size):
            result = self._request(
                partial(collection.get, ids=list(pks), include=["metadatas"]),
                operation="Failed to look up stored chunks in Chroma",
            )
            for pk, metadata in zip(result["ids"], result["metadatas"], strict=True):
                owner = file_by_key.get((metadata or {}).get(FILE_KEY_FIELD, ""))
                if owner is not None:
                    found.setdefault(owner, set()).add(pk)
        return found

    def delete_documents_by_ids(self, *, pks: list[str]) -> tuple[int, int]:
        """Delete records and return (deleted, 0). A missing collection has nothing to delete.

        Raises:
            DocpipeException: Some records were not deleted. The operator ignores a returned count when it cleans
                up soft-deleted documents, which would leave their chunks searchable.
        """
        collection = self._index_manager.get_collection() if pks else None
        if collection is None:
            return 0, 0
        deleted = 0
        last_error: Exception | None = None
        for group in batched(pks, self._records_per_write()):
            error = self._attempt(partial(collection.delete, ids=list(group)))
            if error is None:
                deleted += len(group)
                continue
            last_error = error
            if classify_failure(error) in (FailureKind.PERSISTENT, FailureKind.TEMPORARY):
                break  # retries are used up, or the next group would fail the same way
        if last_error is not None:
            raise to_docpipe_exception(
                exc=last_error,
                operation=f"{len(pks) - deleted} of {len(pks)} records were not deleted from Chroma",
                secrets=self._lease.secrets,
            ) from None
        return deleted, 0

    def get_document_count(self) -> int:
        """Return the number of records in the collection."""
        collection = self._index_manager.get_collection()
        return 0 if collection is None else int(self._request(collection.count, operation="Failed to count records"))

    def query_by_doc_names(self, *, doc_names: list[str], fields: list[str] | None = None) -> list[dict[str, Any]]:
        """Return the records of the named documents as flat dictionaries, limited to fields when given."""
        name_column = self._metadata_columns.get(OperatorConstants.Columns.NAME, DEFAULT_NAME_COLUMN)
        collection = self._index_manager.get_collection() if doc_names else None
        if collection is None:
            return []
        rows: list[dict[str, Any]] = []
        for names in batched(doc_names, FILE_KEYS_PER_LOOKUP):
            where = {name_column: {"$in": list(names)}}
            for page in self._iter_pages(collection=collection, where=where, include=["metadatas", "documents"]):
                for pk, metadata, document in zip(page["ids"], page["metadatas"], page["documents"], strict=True):
                    row = {"id": pk, "document": document, **(metadata or {})}
                    row.pop(FILE_KEY_FIELD, None)
                    rows.append({key: row[key] for key in fields if key in row} if fields else row)
        return rows

    def _iter_pages(self, *, collection: Any, where: dict[str, Any], include: list[str]) -> Iterator[dict[str, Any]]:
        """Yield result pages until one is not full."""
        offset = 0
        while True:
            page = self._request(
                partial(collection.get, where=where, limit=self._page_size, offset=offset, include=include),
                operation="Failed to read from Chroma",
            )
            yield page
            if len(page["ids"]) < self._page_size:
                return
            offset += self._page_size

    def _request(self, action: Callable[[], Any], *, operation: str) -> Any:
        """Run a read with retries and return its result, or raise a redacted DocpipeException."""
        results: list[Any] = []
        error = self._attempt(lambda: results.append(action()))
        if error is not None:
            raise to_docpipe_exception(exc=error, operation=operation, secrets=self._lease.secrets) from None
        return results[0]

    def _require_collection(self) -> Any:
        """Return the collection, or raise when it is missing."""
        collection = self._index_manager.get_collection()
        if collection is None:
            raise DocpipeException(
                message=f"Chroma collection '{self._config.collection_name}' does not exist",
                status_code=500,
                error_code=ErrorCode.OPERATOR_EXECUTION_FAILED,
            )
        return collection
