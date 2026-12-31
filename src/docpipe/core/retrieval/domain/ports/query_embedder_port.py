# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port for turning a question into a vector."""

from abc import ABC, abstractmethod

from docpipe.core.retrieval.domain.models.targets import EmbeddingModel


class QueryEmbedderPort(ABC):
    """Embeds questions with the model a store was built with."""

    @abstractmethod
    async def embed(self, *, model: EmbeddingModel, text: str) -> list[float]:
        """Return the vector for a text, without blocking the event loop."""
