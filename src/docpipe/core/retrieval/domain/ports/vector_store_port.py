# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port for searching one vector store provider."""

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from docpipe.core.retrieval.domain.models.query import Hit
from docpipe.core.retrieval.domain.models.targets import VectorStoreTarget


class VectorStoreQueryPort(ABC):
    """Searches the stores of one provider.

    ``supports_acl_filter`` is off by default, so a new provider is never used for a protected document set
    until its adapter filters by ``allowed_users``.
    """

    provider: ClassVar[str]
    supports_acl_filter: ClassVar[bool] = False

    @abstractmethod
    def check_connection(self, *, connection: Mapping[str, Any]) -> None:
        """Check the settings of a configured connection without connecting.

        Raises:
            pydantic.ValidationError: If a setting is missing or has the wrong type.
        """

    @abstractmethod
    def search(
        self,
        *,
        target: VectorStoreTarget,
        query_vector: Sequence[float],
        query_text: str,
        limit: int,
        timeout_seconds: float,
        document_ids: Sequence[str] = (),
    ) -> list[Hit]:
        """Return at most ``limit`` hits, best first, and only from ``document_ids`` when they are given.

        A store that compares IDs loosely can add hits of other documents, so callers check the ID of each hit.
        This call blocks, so callers run it in a thread. The adapter passes ``timeout_seconds`` to its client,
        because a caller that stops waiting cannot stop the thread.
        """
