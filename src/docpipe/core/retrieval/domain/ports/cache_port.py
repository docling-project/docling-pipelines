# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port for caching search responses."""

from abc import ABC, abstractmethod

from docpipe.core.retrieval.domain.models.query import QueryResponse


class RetrievalCachePort(ABC):
    """Stores responses under a key that already identifies the caller."""

    @abstractmethod
    def get(self, *, key: str) -> QueryResponse | None:
        """Return the cached response, or None when it is missing or expired."""

    @abstractmethod
    def put(self, *, key: str, response: QueryResponse) -> None:
        """Store a response; one that is not ``success`` is ignored."""
