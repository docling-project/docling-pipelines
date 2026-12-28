# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port for reordering the hits of one store."""

from abc import ABC, abstractmethod

from docpipe.core.retrieval.domain.models.query import Hit


class RerankerPort(ABC):
    """Reorders hits by how well they answer the question."""

    @abstractmethod
    async def rerank(self, *, query: str, hits: list[Hit], limit: int) -> list[Hit]:
        """Return at most ``limit`` of the hits, best first."""
