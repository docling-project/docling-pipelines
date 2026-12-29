# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the rerankers. The models are replaced, so nothing is downloaded or sent."""

import asyncio
import threading
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import litellm
import pytest
import sentence_transformers

from docpipe.core.retrieval.adapters.llm.rerankers import CrossEncoderReranker, LiteLLMReranker
from docpipe.core.retrieval.domain.models.query import Hit
from docpipe.core.retrieval.factories.config import RerankerConfig

_HITS = [Hit(document_id="a", text="long", score=0.9), Hit(document_id="b", text="longest", score=0.8)]
_HITS.append(Hit(document_id="c", text=None, score=0.7))


def _config(provider: str, **provider_config: Any) -> RerankerConfig:
    return RerankerConfig.model_validate(
        {"provider": provider, "model_id": "some/model", "provider_config": provider_config}
    )


def _ranked(hits: list[Hit]) -> list[tuple[str | None, float]]:
    return [(hit.document_id, hit.score) for hit in hits]


class TestLiteLLM:
    def test_scores_are_matched_to_their_hits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        results = [{"index": 1, "relevance_score": 0.99}, {"index": 0, "relevance_score": 0.5}]
        results.append({"index": 2, "relevance_score": 0.1})
        request = MagicMock(return_value=SimpleNamespace(results=results))
        monkeypatch.setattr(litellm, "rerank", request)
        reranker = LiteLLMReranker(config=_config("litellm", api_base="http://rerank.internal"))

        best = asyncio.run(reranker.rerank(query="who?", hits=_HITS, limit=2))

        assert _ranked(best) == [("b", 0.99), ("a", 0.5)]
        request.assert_called_once_with(
            model="some/model",
            query="who?",
            documents=["long", "longest", ""],
            top_n=3,
            api_base="http://rerank.internal",
        )

    def test_missing_score_is_an_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        response = SimpleNamespace(results=[{"index": 0, "relevance_score": 0.5}])
        monkeypatch.setattr(litellm, "rerank", lambda **_: response)

        with pytest.raises(KeyError):
            asyncio.run(LiteLLMReranker(config=_config("litellm")).rerank(query="who?", hits=_HITS, limit=2))


class TestCrossEncoder:
    @pytest.fixture
    def load(self, monkeypatch: pytest.MonkeyPatch) -> MagicMock:
        """Replace the model with one that prefers long texts."""
        load = MagicMock()
        load.return_value.predict.side_effect = lambda pairs, **_: [len(text) / 10 for _, text in pairs]
        monkeypatch.setattr(sentence_transformers, "CrossEncoder", load)
        return load

    def test_best_text_comes_first(self, load: MagicMock) -> None:
        reranker = CrossEncoderReranker(config=_config("cross_encoder", max_length=512))
        load.assert_not_called()

        best = asyncio.run(reranker.rerank(query="who?", hits=_HITS, limit=2))

        assert _ranked(best) == [("b", 0.7), ("a", 0.4)]
        load.assert_called_once_with("some/model", max_length=512)

    def test_concurrent_questions_use_one_model_one_after_another(self, load: MagicMock) -> None:
        busy = threading.Lock()

        def _predict(pairs: list[tuple[str, str]], **_: Any) -> list[float]:
            assert busy.acquire(blocking=False), "the model is used twice at once"
            time.sleep(0.02)
            busy.release()
            return [0.0] * len(pairs)

        load.return_value.predict.side_effect = _predict
        reranker = CrossEncoderReranker(config=_config("cross_encoder"))

        async def _ask() -> None:
            await asyncio.gather(*(reranker.rerank(query="who?", hits=_HITS, limit=2) for _ in range(4)))

        asyncio.run(_ask())

        load.assert_called_once()
