# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Where a document set's searchable data lives and how it was built.

Resolved from the data card on every read, never stored, and free of credentials.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal

ConflictKind = Literal["embedding_model", "embedding_dimension"]


class AclState(StrEnum):
    """Whether the source access control lists apply; ``UNKNOWN`` must be treated as protected."""

    PROTECTED = "protected"
    UNPROTECTED = "unprotected"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class EmbeddingSpec:
    """The embedding model behind a vector store; null means the card did not record it."""

    embedding_type: str | None = None
    provider: str | None = None
    model_id: str | None = None
    dimension_size: int | None = None


@dataclass(frozen=True)
class ColumnMapping:
    """Index column names from the ``vectordb`` operator's explicit mappings.

    For a null column, consumers use the operator default. ``allowed_users`` has no default.
    """

    document_id: str | None = None
    document_name: str | None = None
    text: str | None = None
    vector: str | None = None
    sparse: str | None = None
    allowed_users: str | None = None


@dataclass(frozen=True)
class VectorStoreDerivative:
    """One vector store built from a document set."""

    provider: str
    path: str
    connection: str | None = None
    add_sparse_vector: bool | None = None
    similarity: str | None = None
    embedding: EmbeddingSpec | None = None
    column_mapping: ColumnMapping = field(default_factory=ColumnMapping)
    correlatable: bool = True


@dataclass(frozen=True)
class DerivativeConflict:
    """One store was recorded with different embeddings, by several flows or by one.

    Deliberately names no model, index, or path.
    """

    provider: str
    kind: ConflictKind


@dataclass(frozen=True)
class DocumentSetDerivative:
    """Everything resolved from one document set's card."""

    document_set_id: str | None = None
    name: str | None = None
    updated_at: datetime | None = None
    vector_stores: list[VectorStoreDerivative] = field(default_factory=list)
    acl_state: AclState = AclState.UNKNOWN
    acl_protected: bool = True
    purpose: str | None = None
    summary: str | None = None
    language: str | None = None
    conflicts: list[DerivativeConflict] = field(default_factory=list)
