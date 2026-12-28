# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for building the retrieval service from the configuration."""

from typing import Any
from unittest.mock import MagicMock

import pytest

from docpipe.core.retrieval.factories import retrieval_factory
from docpipe.core.retrieval.factories.retrieval_factory import RetrievalServiceFactory, RetrievalServices
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader

_LLM = {"provider": "litellm", "model_id": "m"}


@pytest.fixture
def logged(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    logger = MagicMock()
    monkeypatch.setattr(retrieval_factory, "logger", logger)
    return logger


def _create(monkeypatch: pytest.MonkeyPatch, block: Any) -> RetrievalServices | None:
    monkeypatch.setattr(DocpipeConfigLoader, "get", lambda **_: block)
    return RetrievalServiceFactory.create(build_resolver=MagicMock())


def test_enabled_service_knows_every_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    services = _create(monkeypatch, {"enabled": True})

    assert services is not None
    assert set(services.search._adapters) == {"opensearch", "milvus", "weaviate"}
    assert services.search._cache is not None
    assert services.search._synthesizer._model is None


def test_optional_parts_follow_the_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    bridge = MagicMock()
    monkeypatch.setattr(retrieval_factory, "InferenceBridge", bridge)

    services = _create(monkeypatch, {"enabled": True, "llm": _LLM, "cache": {"enabled": False}})

    assert services is not None
    assert services.search._cache is None
    assert services.search._synthesizer._model is bridge.return_value


@pytest.mark.parametrize("block", [{}, {"enabled": False}])
def test_disabled_opens_no_storage(monkeypatch: pytest.MonkeyPatch, logged: MagicMock, block: dict[str, Any]) -> None:
    monkeypatch.setattr(DocpipeConfigLoader, "get", lambda **_: block)
    build_resolver = MagicMock()

    assert RetrievalServiceFactory.create(build_resolver=build_resolver) is None
    build_resolver.assert_not_called()
    logged.error.assert_not_called()


def test_unreachable_storage_disables_retrieval_instead_of_stopping_the_server(
    monkeypatch: pytest.MonkeyPatch, logged: MagicMock
) -> None:
    monkeypatch.setattr(DocpipeConfigLoader, "get", lambda **_: {"enabled": True})
    build_resolver = MagicMock(side_effect=ConnectionError("db.internal refused"))

    assert RetrievalServiceFactory.create(build_resolver=build_resolver) is None
    assert "db.internal" not in str(logged.error.call_args)


def test_invalid_configuration_disables_retrieval_without_logging_values(
    monkeypatch: pytest.MonkeyPatch, logged: MagicMock
) -> None:
    mixed_block = {"host": "search.internal", "eu": {"password": "hunter2"}}  # pragma: allowlist secret

    assert _create(monkeypatch, {"enabled": True, "vector_stores": {"opensearch": mixed_block}}) is None

    message = str(logged.error.call_args)
    assert "vector_stores" in message
    assert "hunter2" not in message
    assert "search.internal" not in message


@pytest.mark.parametrize("provider", ["opensearch", "milvus", "weaviate"])
def test_unusable_connection_setting_disables_retrieval_without_logging_the_value(
    monkeypatch: pytest.MonkeyPatch, logged: MagicMock, provider: str
) -> None:
    stores = {provider: {"eu": {"host": "search.internal"}, "us": {"host": ["search.internal"]}}}

    assert _create(monkeypatch, {"enabled": True, "vector_stores": stores}) is None

    message = logged.error.call_args.args[1]
    assert f"retrieval.vector_stores.{provider}.us.host" in message
    assert "search.internal" not in message


def test_usable_connections_are_accepted_without_connecting(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = {"host": "unreachable.invalid", "port": "1234"}
    stores = dict.fromkeys(("opensearch", "milvus", "weaviate", "another"), connection)

    assert _create(monkeypatch, {"enabled": True, "vector_stores": stores}) is not None


def test_unusable_model_disables_retrieval_without_logging_the_error(
    monkeypatch: pytest.MonkeyPatch, logged: MagicMock
) -> None:
    failing_bridge = MagicMock(side_effect=RuntimeError("no access to https://llm.internal"))
    monkeypatch.setattr(retrieval_factory, "InferenceBridge", failing_bridge)

    assert _create(monkeypatch, {"enabled": True, "llm": _LLM}) is None
    assert "llm.internal" not in str(logged.error.call_args)
