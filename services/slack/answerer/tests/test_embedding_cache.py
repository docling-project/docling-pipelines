# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the query embedder cache."""

import random
from typing import Any
from unittest.mock import patch

import pytest

from slack_answerer.application.embedding_cache import EmbeddingClientCache
from slack_answerer.domain.exceptions import (
    EmbeddingConfigurationError,
    FlowLookupError,
)
from slack_common.testing import FakeClock


class FakeEmbeddingAdapter:
    """Fake embedding adapter returning predictable vectors."""

    def __init__(self, *, provider: str = "huggingface", model_id: str = "model-1", tag: str = "v1") -> None:
        self.provider = provider
        self.model_id = model_id
        self.tag = tag

    def generate_embeddings(self, *, text: str) -> list[float]:
        """Return vectors prefixed by tag identifier."""
        return [0.1, 0.2, 0.3, float(len(text))]


def _valid_flow(model_id: str = "BAAI/bge-base-en-v1.5") -> dict[str, Any]:
    return {
        "flow_name": "slack-rag-kafka-milvus",
        "flow": [
            {
                "type": "embeddings",
                "name": "generate_embeddings",
                "config": {
                    "provider": "huggingface",
                    "provider_config": {
                        "model_id": model_id,
                        "use_local": True,
                    },
                },
            }
        ],
    }


def test_missing_flow_fails_at_startup() -> None:
    def resolver(_routing_key: str) -> dict[str, Any] | None:
        return None

    with pytest.raises(FlowLookupError, match="not found at startup"):
        EmbeddingClientCache(flow_resolver=resolver)


def test_missing_embeddings_node_fails_at_startup() -> None:
    def resolver(_routing_key: str) -> dict[str, Any] | None:
        return {"flow_name": "no-embeddings", "flow": [{"type": "chunker"}]}

    with pytest.raises(EmbeddingConfigurationError, match="has no embeddings operator"):
        EmbeddingClientCache(flow_resolver=resolver)


def test_binary_embeddings_rejected_at_startup() -> None:
    def resolver(_routing_key: str) -> dict[str, Any] | None:
        return {
            "flow_name": "binary-flow",
            "flow": [
                {
                    "type": "embeddings",
                    "config": {
                        "provider": "huggingface",
                        "embedding_type": "binary",
                        "provider_config": {"model_id": "test-model"},
                    },
                }
            ],
        }

    with pytest.raises(EmbeddingConfigurationError, match="Binary embeddings are not supported"):
        EmbeddingClientCache(flow_resolver=resolver)


def test_sparse_only_embeddings_rejected_at_startup() -> None:
    def resolver(_routing_key: str) -> dict[str, Any] | None:
        return {
            "flow_name": "sparse-flow",
            "flow": [
                {
                    "type": "embeddings",
                    "config": {
                        "provider": "sparse",
                        "provider_config": {"model_id": "splade-model"},
                    },
                }
            ],
        }

    with pytest.raises(EmbeddingConfigurationError, match="Sparse-only embeddings are not supported"):
        EmbeddingClientCache(flow_resolver=resolver)


def test_successful_client_creation_and_embed() -> None:
    flow = _valid_flow("model-1")
    factory_calls: list[tuple[str, str, dict[str, Any]]] = []

    def resolver(_routing_key: str) -> dict[str, Any] | None:
        return flow

    def adapter_factory(provider: str, model_id: str, provider_config: dict[str, Any]) -> Any:
        factory_calls.append((provider, model_id, provider_config))
        return FakeEmbeddingAdapter(provider=provider, model_id=model_id)

    cache = EmbeddingClientCache(flow_resolver=resolver, adapter_factory=adapter_factory)

    vec = cache.embed(text="Hello world")
    assert len(vec) == 4
    assert len(factory_calls) == 1
    assert factory_calls[0][0] == "huggingface"
    assert factory_calls[0][1] == "model-1"


def test_changed_configuration_picked_up_after_refresh() -> None:
    clock = FakeClock()
    current_flow = _valid_flow("model-v1")
    created_adapters: list[FakeEmbeddingAdapter] = []

    def resolver(_routing_key: str) -> dict[str, Any] | None:
        return current_flow

    def adapter_factory(provider: str, model_id: str, _provider_config: dict[str, Any]) -> Any:
        adapter = FakeEmbeddingAdapter(provider=provider, model_id=model_id, tag=model_id)
        created_adapters.append(adapter)
        return adapter

    cache = EmbeddingClientCache(
        flow_resolver=resolver,
        adapter_factory=adapter_factory,
        refresh_interval_seconds=60.0,
        time_fn=clock.monotonic,
        rng=random.Random(42),
    )

    assert len(created_adapters) == 1
    assert created_adapters[0].model_id == "model-v1"

    # Multiple queries before refresh time reuse the same client
    clock.advance(30.0)
    cache.embed(text="Query 1")
    cache.embed(text="Query 2")
    assert len(created_adapters) == 1

    # Update flow definition
    current_flow = _valid_flow("model-v2")

    # Advance past the refresh interval (60s ± 20%)
    clock.advance(50.0)  # total 80s
    cache.embed(text="Query 3")

    assert len(created_adapters) == 2
    assert created_adapters[1].model_id == "model-v2"


def test_refresh_failure_falls_back_to_existing_client() -> None:
    clock = FakeClock()
    valid_flow = _valid_flow("model-v1")
    should_fail = [False]

    def resolver(_routing_key: str) -> dict[str, Any] | None:
        if should_fail[0]:
            return None
        return valid_flow

    def adapter_factory(provider: str, model_id: str, _provider_config: dict[str, Any]) -> Any:
        return FakeEmbeddingAdapter(provider=provider, model_id=model_id)

    cache = EmbeddingClientCache(
        flow_resolver=resolver,
        adapter_factory=adapter_factory,
        refresh_interval_seconds=60.0,
        time_fn=clock.monotonic,
    )

    # First embed works
    vec = cache.embed(text="Query 1")
    assert len(vec) == 4

    # Trigger failure during refresh
    should_fail[0] = True
    clock.advance(100.0)

    # Still succeeds using cached adapter
    vec2 = cache.embed(text="Query 2")
    assert len(vec2) == 4


def test_non_startup_refresh_retains_cached_client_on_broken_config_and_factory_error() -> None:
    clock = FakeClock()
    current_flow: dict[str, Any] = _valid_flow("model-v1")
    fail_factory = [False]

    def resolver(_routing_key: str) -> dict[str, Any] | None:
        return current_flow

    def adapter_factory(provider: str, model_id: str, _provider_config: dict[str, Any]) -> Any:
        if fail_factory[0]:
            raise RuntimeError("huggingface download failed")
        return FakeEmbeddingAdapter(provider=provider, model_id=model_id)

    cache = EmbeddingClientCache(
        flow_resolver=resolver,
        adapter_factory=adapter_factory,
        refresh_interval_seconds=60.0,
        time_fn=clock.monotonic,
    )
    assert len(cache.embed(text="initial")) == 4

    # 1. Refreshed flow temporarily has unsupported binary embeddings -> retain cached client
    current_flow = {
        "flow_name": "broken",
        "flow": [{"type": "embeddings", "config": {"provider": "huggingface", "embedding_type": "binary"}}],
    }
    clock.advance(100.0)
    assert len(cache.embed(text="still works on bad config")) == 4

    # 2. Refreshed flow has valid new config, but adapter_factory raises -> retain cached client
    current_flow = _valid_flow("model-v2")
    fail_factory[0] = True
    clock.advance(100.0)
    assert len(cache.embed(text="still works on factory error")) == 4


def test_default_adapter_factory_fallback() -> None:
    flow = _valid_flow("model-default")

    def resolver(_routing_key: str) -> dict[str, Any] | None:
        return flow

    mock_adapter = FakeEmbeddingAdapter(model_id="model-default")
    with patch(
        "docpipe.core.adapters.llm_adapter_factory.LLMAdapterFactory.create_embedding_adapter",
        return_value=mock_adapter,
    ):
        cache = EmbeddingClientCache(flow_resolver=resolver)
        vec = cache.embed(text="Test fallback embedding")
        assert len(vec) == 4
