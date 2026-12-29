# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""What a search needs to know about one vector store."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, kw_only=True)
class EmbeddingModel:
    """The model that embeds the question; stores with an equal one share a single embedding call."""

    provider: str
    model_id: str


@dataclass(frozen=True, kw_only=True)
class VectorStoreTarget:
    """One vector store to search for one document set.

    ``connection`` holds credentials, so it stays out of ``repr``. ``acl_user`` and ``allowed_users_field`` are
    set only for a protected document set, and then every hit must be readable by that user. ``correlatable`` tells
    whether the hits carry the ``id`` that the document set's table uses.
    """

    document_set_id: str
    provider: str
    path: str
    connection: Mapping[str, Any] = field(repr=False)
    embedding: EmbeddingModel
    document_id_field: str
    document_name_field: str
    text_field: str
    vector_field: str
    sparse_field: str | None = None
    correlatable: bool = False
    allowed_users_field: str | None = None
    acl_user: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        # Half a filter would search a protected store unfiltered.
        if (self.acl_user is None) != (self.allowed_users_field is None):
            raise ValueError("acl_user and allowed_users_field must be set together")
