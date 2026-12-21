# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Milvus adapter for channel-scoped vector retrieval."""

import logging
from collections.abc import Sequence
from typing import Any, Protocol

from slack_answerer.domain.exceptions import MalformedChannelIdError
from slack_answerer.domain.models import CHANNEL_ID_PATTERN, RetrievedChunk
from slack_answerer.domain.ports import VectorReadPort
from slack_common.metrics import MetricsRegistry

logger = logging.getLogger(__name__)

# Milvus error codes meaning "no usable index yet": collection not found, collection not loaded, index not found.
# Every other failure (network, timeout, auth, server error) is an outage and must be retried, not answered as empty.
NOT_READY_ERROR_CODES = frozenset({100, 101, 700})
METRIC_CHANNEL_MISMATCH_DROPPED = "slack_answerer_channel_mismatch_dropped_total"


class MilvusClientProtocol(Protocol):
    """Minimal Milvus client subset used by :class:`MilvusVectorReadAdapter`."""

    def search(
        self,
        *,
        collection_name: str,
        data: list[list[float]],
        filter: str,
        limit: int,
        output_fields: list[str],
    ) -> Any:
        """Search ``collection_name`` with a required ``filter`` expression."""
        ...


class MilvusVectorReadAdapter(VectorReadPort):
    """Channel-scoped vector retrieval over a shared Milvus collection.

    Every query strictly filters on ``channel_id == '<channel_id>'`` where ``channel_id`` matches
    ``^[CG][A-Z0-9]+$``. As defense-in-depth against backend or filter bugs, every returned row is verified
    against the requested ``channel_id`` and any mismatch is dropped and counted.
    """

    def __init__(self, *, client: MilvusClientProtocol, metrics: MetricsRegistry | None = None) -> None:
        """Initialize the Milvus vector reader with a MilvusClient instance and optional metrics registry."""
        self._client = client
        self._metrics = metrics or MetricsRegistry()
        self._metrics.describe(
            name=METRIC_CHANNEL_MISMATCH_DROPPED,
            text="Number of search hits dropped because their channel_id did not match the query channel",
        )

    def search(
        self,
        *,
        collection: str,
        channel_id: str,
        vector: Sequence[float],
        top_k: int = 5,
        min_score: float = 0.0,
    ) -> list[RetrievedChunk]:
        """Search the collection for chunks matching ``vector``, filtered strictly to ``channel_id``.

        Args:
            collection: Shared Milvus collection name.
            channel_id: Slack channel ID matching ``^[CG][A-Z0-9]+$``.
            vector: Dense query embedding vector.
            top_k: Maximum number of hits to request.
            min_score: Minimum similarity score required for a hit to be returned.

        Returns:
            Verified :class:`RetrievedChunk` list belonging solely to ``channel_id`` (empty if the
            collection is absent or not yet loaded/indexed).

        Raises:
            MalformedChannelIdError: If ``channel_id`` does not match ``^[CG][A-Z0-9]+$``.
            Exception: Propagates non-not-ready Milvus outages for upstream retry/DLQ.
        """
        self._validate_channel_id(channel_id=channel_id)

        if not self._is_collection_ready(collection=collection):
            logger.info("Collection %s is not ready or does not exist; returning empty results", collection)
            return []

        filter_expr = f'channel_id == "{channel_id}"'

        try:
            results = self._client.search(
                collection_name=collection,
                data=[list(vector)],
                filter=filter_expr,
                limit=top_k,
                output_fields=[
                    "pk",
                    "channel_id",
                    "message_ts",
                    "thread_ts",
                    "permalink",
                    "text",
                    "content",
                    "author_id",
                    "source_id",
                ],
            )
        except Exception as exc:
            code = getattr(exc, "code", None)
            if code in NOT_READY_ERROR_CODES:
                logger.info(
                    "Collection %s has no usable index yet (code %s); returning empty results", collection, code
                )
                return []
            logger.warning("Milvus search query on %s failed: %s", collection, type(exc).__name__)
            raise

        chunks: list[RetrievedChunk] = []
        if not results:
            return chunks

        hits = results[0] if isinstance(results, list) and results else []
        for hit in hits:
            chunk = self._parse_and_verify_hit(hit=hit, expected_channel_id=channel_id, min_score=min_score)
            if chunk is not None:
                chunks.append(chunk)

        return chunks

    @staticmethod
    def _validate_channel_id(*, channel_id: str) -> None:
        """Verify that channel_id is a valid public or private channel identifier."""
        if not channel_id or not CHANNEL_ID_PATTERN.match(channel_id):
            msg = f"Invalid channel_id for retrieval: {channel_id!r}"
            raise MalformedChannelIdError(msg)

    def _is_collection_ready(self, *, collection: str) -> bool:
        """Return whether the collection exists and is loaded; connectivity errors propagate to the caller."""
        if hasattr(self._client, "has_collection") and not self._client.has_collection(collection_name=collection):
            return False
        if hasattr(self._client, "get_load_state"):
            state = self._client.get_load_state(collection_name=collection).get("state")
            return str(getattr(state, "name", state)) == "Loaded"
        return True

    def _parse_and_verify_hit(self, *, hit: Any, expected_channel_id: str, min_score: float) -> RetrievedChunk | None:
        """Parse one Milvus search hit and verify channel isolation."""
        entity: dict[str, Any] = {}
        distance: float = 0.0

        if isinstance(hit, dict):
            entity = hit.get("entity", hit)
            raw_dist = hit.get("distance")
            if raw_dist is None:
                raw_dist = hit.get("score", 0.0)
            distance = float(raw_dist) if raw_dist is not None else 0.0
        else:
            entity = getattr(hit, "entity", {}) or {}
            raw_dist = getattr(hit, "distance", None)
            if raw_dist is None:
                raw_dist = getattr(hit, "score", 0.0)
            distance = float(raw_dist) if raw_dist is not None else 0.0

        # Score filter
        if distance < min_score:
            return None

        hit_channel_id = str(entity.get("channel_id", "")).strip()
        if hit_channel_id != expected_channel_id:
            self._metrics.inc(METRIC_CHANNEL_MISMATCH_DROPPED)
            logger.warning(
                "Channel isolation mismatch dropped: expected %s but got %s",
                expected_channel_id,
                hit_channel_id,
            )
            return None

        pk = str(entity.get("pk", "") or entity.get("id", ""))
        message_ts = str(entity.get("message_ts", ""))
        thread_ts = str(entity.get("thread_ts", "") or message_ts)
        content = str(entity.get("text", "") or entity.get("content", ""))
        permalink = str(entity.get("permalink", ""))
        author_id = str(entity.get("author_id", ""))
        source_id = str(entity.get("source_id", ""))

        return RetrievedChunk(
            pk=pk,
            channel_id=hit_channel_id,
            message_ts=message_ts,
            thread_ts=thread_ts,
            content=content,
            permalink=permalink,
            score=distance,
            author_id=author_id,
            source_id=source_id,
        )
