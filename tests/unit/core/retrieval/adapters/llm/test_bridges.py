# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the embedding and inference bridges."""

import asyncio
import logging
import threading
import time
from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory
from docpipe.core.retrieval.adapters.llm.embedding_bridge import EmbeddingBridge
from docpipe.core.retrieval.adapters.llm.inference_bridge import InferenceBridge
from docpipe.core.retrieval.domain.models.targets import EmbeddingModel
from docpipe.core.retrieval.factories.config import EmbeddingsConfig, LLMConfig

_MODEL = EmbeddingModel(provider="litellm", model_id="openai/small")


@pytest.fixture
def create(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace the adapter factory; a new adapter returns the question's length as its vector."""
    create = MagicMock()
    create.return_value.get_max_concurrent_requests.return_value = 1
    create.return_value.generate_embeddings.side_effect = lambda *, text: [float(len(text))]
    monkeypatch.setattr(LLMAdapterFactory, "create_embedding_adapter", create)
    return create


def test_adapter_gets_the_settings_of_its_provider(create: MagicMock) -> None:
    settings = {"api_base": "http://localhost:11434/v1"}
    bridge = EmbeddingBridge(config=EmbeddingsConfig(providers={"litellm": settings, "watsonx": {"url": "other"}}))

    assert asyncio.run(bridge.embed(model=_MODEL, text="four")) == [4.0]
    create.assert_called_once_with(provider="litellm", model_id="openai/small", provider_config=settings)


def test_concurrent_questions_share_one_adapter(create: MagicMock) -> None:
    adapter = create.return_value

    def _slow_create(**_: object) -> MagicMock:
        time.sleep(0.05)
        return adapter

    create.side_effect = _slow_create
    bridge = EmbeddingBridge(config=EmbeddingsConfig())

    async def _ask() -> list[list[float]]:
        return await asyncio.gather(*(bridge.embed(model=_MODEL, text="x" * size) for size in (1, 2, 3)))

    assert asyncio.run(_ask()) == [[1.0], [2.0], [3.0]]
    create.assert_called_once()


@pytest.mark.parametrize("allowed", [1, 2])
def test_model_gets_no_more_calls_at_once_than_it_allows(create: MagicMock, allowed: int) -> None:
    running: list[str] = []
    seen_at_once = []

    def _embed(*, text: str) -> list[float]:
        running.append(text)
        time.sleep(0.05)
        seen_at_once.append(len(running))
        running.remove(text)
        return [1.0]

    create.return_value.get_max_concurrent_requests.return_value = allowed
    create.return_value.generate_embeddings.side_effect = _embed
    bridge = EmbeddingBridge(config=EmbeddingsConfig())

    async def _ask() -> None:
        await asyncio.gather(*(bridge.embed(model=_MODEL, text=str(number)) for number in range(4)))

    asyncio.run(_ask())

    assert max(seen_at_once) == allowed


def test_each_model_has_its_own_adapter(create: MagicMock) -> None:
    bridge = EmbeddingBridge(config=EmbeddingsConfig())

    for model in (_MODEL, replace(_MODEL, model_id="openai/large"), replace(_MODEL, provider="watsonx"), _MODEL):
        asyncio.run(bridge.embed(model=model, text="q"))

    assert create.call_count == 3


def test_failed_adapter_is_created_again(create: MagicMock) -> None:
    create.side_effect = [ValueError("model server is down"), create.return_value]
    bridge = EmbeddingBridge(config=EmbeddingsConfig())

    with pytest.raises(ValueError, match="down"):
        asyncio.run(bridge.embed(model=_MODEL, text="q"))

    assert asyncio.run(bridge.embed(model=_MODEL, text="q")) == [1.0]


def test_embedding_runs_outside_the_event_loop(create: MagicMock) -> None:
    create.return_value.generate_embeddings.side_effect = lambda **_: threading.current_thread()

    assert asyncio.run(EmbeddingBridge(config=EmbeddingsConfig()).embed(model=_MODEL, text="q")) is not (
        threading.current_thread()
    )


def test_model_calls_are_not_logged(
    create: MagicMock, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The watsonx client, for one, logs its URL and, at DEBUG, the messages."""

    def _call(**arguments: object) -> str:
        logging.getLogger("docpipe.integrations.rest_client").error("Body: %s", arguments)
        return "ok"

    create.return_value.generate_embeddings.side_effect = _call
    create.return_value.chat.side_effect = _call
    monkeypatch.setattr(LLMAdapterFactory, "create_inference_adapter", create)
    inference = InferenceBridge(config=LLMConfig(provider="litellm", model_id="openai/chat"))

    asyncio.run(EmbeddingBridge(config=EmbeddingsConfig()).embed(model=_MODEL, text="question"))
    asyncio.run(inference.chat(messages=[{"role": "user", "content": "question"}]))

    assert create.return_value.generate_embeddings.called
    assert create.return_value.chat.called
    assert caplog.text == ""


def test_inference_uses_the_configured_model(monkeypatch: pytest.MonkeyPatch) -> None:
    create = MagicMock()
    create.return_value.chat.side_effect = lambda *, messages: (messages, threading.current_thread())
    monkeypatch.setattr(LLMAdapterFactory, "create_inference_adapter", create)
    config = LLMConfig(provider="litellm", model_id="openai/chat", provider_config={"timeout": 5})
    messages = [{"role": "user", "content": "hi"}]

    sent, thread = asyncio.run(InferenceBridge(config=config).chat(messages=messages))

    create.assert_called_once_with(provider="litellm", model_id="openai/chat", provider_config={"timeout": 5})
    assert sent == messages
    assert thread is not threading.current_thread()
