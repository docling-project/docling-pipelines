# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Embedding client cache with jittered refresh and single-flight resolution."""

import hashlib
import json
import logging
import random
import threading
import time
from collections.abc import Callable
from typing import Any

from slack_answerer.domain.exceptions import (
    EmbeddingConfigurationError,
    FlowLookupError,
)
from slack_answerer.domain.ports import QueryEmbedderPort
from slack_kafka_contracts.constants import ROUTING_KEY_INGEST

logger = logging.getLogger(__name__)

FlowResolver = Callable[[str], dict[str, Any] | None]
AdapterFactory = Callable[[str, str, dict[str, Any]], Any]


def _canonical_digest(config: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 digest of a configuration dictionary."""
    serialized = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class EmbeddingClientCache(QueryEmbedderPort):
    """Caches query embedding clients derived from the flow mapped to ``slack.ingest``.

    Ensures query vectors are generated using the exact same embedding model configuration as the ingest
    pipeline. Refreshes flow metadata periodically with ±20% jitter and single-flight synchronization.
    Rejects binary and sparse-only embedding configurations at startup.
    """

    def __init__(
        self,
        *,
        flow_resolver: FlowResolver,
        adapter_factory: AdapterFactory | None = None,
        routing_key: str = ROUTING_KEY_INGEST,
        refresh_interval_seconds: float = 60.0,
        time_fn: Callable[[], float] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        """Initialize the embedding client cache and perform startup validation."""
        self._flow_resolver = flow_resolver
        self._adapter_factory = adapter_factory or self._default_adapter
        self._routing_key = routing_key
        self._refresh_interval = max(1.0, refresh_interval_seconds)
        self._time_fn = time_fn or time.monotonic
        self._rng = rng or random.Random()  # nosec B311 - refresh jitter, not security

        self._lock = threading.Lock()
        self._current_flow_id: str = ""
        self._current_digest: str = ""
        self._current_adapter: Any = None
        self._next_refresh_at: float = 0.0

        # Validate and build the initial embedding client at startup
        self._refresh_client(force=True)

    def embed(self, *, text: str) -> list[float]:
        """Generate a dense query embedding vector for the given text."""
        self._maybe_refresh()
        with self._lock:
            adapter = self._current_adapter

        if adapter is None:
            msg = f"No embedding client available for routing key {self._routing_key!r}"
            raise EmbeddingConfigurationError(msg)

        if hasattr(adapter, "generate_embeddings"):
            try:
                res = adapter.generate_embeddings(text=text)
                if isinstance(res, list):
                    return [float(x) for x in res]
            except TypeError:
                pass
            try:
                res = adapter.generate_embeddings(texts=[text])
                if isinstance(res, list) and res:
                    first = res[0]
                    if hasattr(first, "tolist"):
                        return list(first.tolist())
                    return list(first)
            except TypeError:
                pass
        elif hasattr(adapter, "embed"):
            return list(adapter.embed(text=text))
        elif callable(adapter):
            return list(adapter(text))

        msg = f"Cached adapter {type(adapter).__name__} does not implement embedding generation"
        raise EmbeddingConfigurationError(msg)

    def _maybe_refresh(self) -> None:
        """Check if the jittered refresh interval has passed, and refresh if needed."""
        now = self._time_fn()
        if now < self._next_refresh_at:
            return

        with self._lock:
            if self._time_fn() < self._next_refresh_at:
                return
            self._refresh_client(force=False)

    def _refresh_client(self, *, force: bool) -> None:
        """Fetch flow definition, validate embeddings configuration, and update cache if changed."""
        try:
            flow_def = self._flow_resolver(self._routing_key)
        except FlowLookupError as exc:
            if force:
                raise
            logger.warning(
                "Flow lookup for %s failed during refresh; retaining cached client: %s", self._routing_key, exc
            )
            self._schedule_next_refresh()
            return
        if not flow_def:
            if force:
                msg = f"Flow mapped to routing key {self._routing_key!r} not found at startup"
                raise FlowLookupError(msg)
            logger.warning(
                "Flow lookup for %s returned None during refresh; retaining cached client", self._routing_key
            )
            self._schedule_next_refresh()
            return

        flow_id = str(flow_def.get("flow_id", flow_def.get("flow_name", self._routing_key)))
        embeddings_config = self._extract_embeddings_node_config(flow_def=flow_def)
        digest = _canonical_digest(embeddings_config)

        if not force and flow_id == self._current_flow_id and digest == self._current_digest:
            self._schedule_next_refresh()
            return

        provider = str(embeddings_config.get("provider", "")).strip().lower()
        provider_config = dict(embeddings_config.get("provider_config", {}))
        model_id = str(provider_config.get("model_id", provider_config.get("model_name", ""))).strip()

        if not provider or not model_id:
            msg = f"Flow {flow_id!r} embeddings operator missing provider or model_id"
            raise EmbeddingConfigurationError(msg)

        logger.info(
            "Building query embedding client for flow %s (provider=%s, model=%s, digest=%s)",
            flow_id,
            provider,
            model_id,
            digest[:8],
        )

        adapter = self._adapter_factory(provider, model_id, provider_config)

        self._current_flow_id = flow_id
        self._current_digest = digest
        self._current_adapter = adapter
        self._schedule_next_refresh()

    def _schedule_next_refresh(self) -> None:
        """Schedule the next metadata refresh with ±20% uniform jitter."""
        jitter_factor = 1.0 + self._rng.uniform(-0.2, 0.2)
        interval = self._refresh_interval * jitter_factor
        self._next_refresh_at = self._time_fn() + interval

    @staticmethod
    def _extract_embeddings_node_config(*, flow_def: dict[str, Any]) -> dict[str, Any]:
        """Extract and validate the embeddings operator configuration from a flow definition."""
        nodes = flow_def.get("flow", [])
        if not isinstance(nodes, list):
            msg = "Flow definition missing 'flow' node list"
            raise EmbeddingConfigurationError(msg)

        embeddings_node: dict[str, Any] | None = None
        for node in nodes:
            if isinstance(node, dict) and node.get("type") == "embeddings":
                embeddings_node = node
                break

        if not embeddings_node:
            msg = "Flow mapped to slack.ingest has no embeddings operator"
            raise EmbeddingConfigurationError(msg)

        config = embeddings_node.get("config", {})
        if not isinstance(config, dict):
            msg = "Embeddings operator missing configuration"
            raise EmbeddingConfigurationError(msg)

        # Check for unsupported binary or sparse-only embeddings
        emb_type = str(config.get("embedding_type", "")).strip().lower()
        if emb_type == "binary":
            msg = "Binary embeddings are not supported for dense vector retrieval"
            raise EmbeddingConfigurationError(msg)

        provider = str(config.get("provider", "")).strip().lower()
        if provider in {"sparse", "sparse_only"} or config.get("sparse_only") is True:
            msg = "Sparse-only embeddings are not supported for dense vector retrieval"
            raise EmbeddingConfigurationError(msg)

        return config

    @staticmethod
    def _default_adapter(provider: str, model_id: str, provider_config: dict[str, Any]) -> Any:
        """Positional ``AdapterFactory`` form of :meth:`_default_adapter_factory`."""
        return EmbeddingClientCache._default_adapter_factory(
            provider=provider, model_id=model_id, provider_config=provider_config
        )

    @staticmethod
    def _default_adapter_factory(*, provider: str, model_id: str, provider_config: dict[str, Any]) -> Any:
        """Default adapter factory importing LLMAdapterFactory from docpipe."""
        try:
            from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory  # type: ignore[import-untyped]

            return LLMAdapterFactory.create_embedding_adapter(
                provider=provider,
                model_id=model_id,
                provider_config=provider_config,
            )
        except ImportError as exc:
            msg = "docpipe is required for creating real embedding adapters"
            raise EmbeddingConfigurationError(msg) from exc
