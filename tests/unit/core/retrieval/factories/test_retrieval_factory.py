# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for building the retrieval service from the configuration."""

from typing import Any
from unittest.mock import MagicMock

import pytest

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.retrieval.adapters.llm.rerankers import CrossEncoderReranker, LiteLLMReranker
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
    return RetrievalServiceFactory.create(build_resolver=MagicMock(), build_document_sets=MagicMock())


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


@pytest.mark.parametrize(
    ("setting", "expected"),
    [
        ("none", type(None)),
        ({"provider": "cross_encoder", "model_id": "m"}, CrossEncoderReranker),
        ({"provider": "litellm", "model_id": "m"}, LiteLLMReranker),
    ],
)
def test_reranker_follows_the_configuration(
    monkeypatch: pytest.MonkeyPatch, setting: str | dict[str, str], expected: type
) -> None:
    services = _create(monkeypatch, {"enabled": True, "vector": {"reranker": setting}})

    assert services is not None
    assert type(services.search._retriever._reranker) is expected


@pytest.mark.parametrize("block", [{}, {"enabled": False}])
def test_disabled_opens_no_storage(monkeypatch: pytest.MonkeyPatch, logged: MagicMock, block: dict[str, Any]) -> None:
    monkeypatch.setattr(DocpipeConfigLoader, "get", lambda **_: block)
    build_resolver = MagicMock()

    assert RetrievalServiceFactory.create(build_resolver=build_resolver, build_document_sets=MagicMock()) is None
    build_resolver.assert_not_called()
    logged.error.assert_not_called()


def test_unreachable_storage_disables_retrieval_instead_of_stopping_the_server(
    monkeypatch: pytest.MonkeyPatch, logged: MagicMock
) -> None:
    monkeypatch.setattr(DocpipeConfigLoader, "get", lambda **_: {"enabled": True})
    build_resolver = MagicMock(side_effect=ConnectionError("db.internal refused"))

    assert RetrievalServiceFactory.create(build_resolver=build_resolver, build_document_sets=MagicMock()) is None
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


class TestSql:
    @staticmethod
    def _create(
        monkeypatch: pytest.MonkeyPatch, *, assets: dict[str, Any], **block: Any
    ) -> tuple[RetrievalServices | None, MagicMock]:
        config = {
            "retrieval": {"enabled": True, "llm": _LLM, "sql": {"enabled": True}} | block,
            "assets_management": assets,
        }
        monkeypatch.setattr(DocpipeConfigLoader, "get", lambda *, key, **_: config[key])
        monkeypatch.setattr(retrieval_factory, "InferenceBridge", MagicMock())
        build_document_sets = MagicMock()
        services = RetrievalServiceFactory.create(build_resolver=MagicMock(), build_document_sets=build_document_sets)
        return services, build_document_sets

    @pytest.mark.parametrize("block", [{"sql": {}}, {"llm": None}], ids=["switched-off", "no-model"])
    def test_disabled_sql_builds_nothing(
        self, monkeypatch: pytest.MonkeyPatch, logged: MagicMock, block: dict[str, Any]
    ) -> None:
        services, build_document_sets = self._create(monkeypatch, assets={}, **block)

        assert services is not None
        assert services.search._sql_retriever is None
        build_document_sets.assert_not_called()
        logged.warning.assert_not_called()

    @pytest.mark.parametrize(
        ("settings", "path"),
        [({"database_path": "data/x.duckdb"}, "data/x.duckdb"), ({}, DocpipeConstants.DOCUMENT_SET_DEFAULT_DB_PATH)],
    )
    def test_queries_use_the_file_of_the_data_store(
        self, monkeypatch: pytest.MonkeyPatch, settings: dict[str, str], path: str
    ) -> None:
        services, _ = self._create(
            monkeypatch, assets={"documentset_repository": {"type": "postgres", "config": settings}}
        )

        assert services is not None
        retriever = services.search._sql_retriever
        assert retriever is not None
        assert retriever._engine._database_path == path  # type: ignore[attr-defined]
        assert retriever._source._database_path == path  # type: ignore[attr-defined]

    @pytest.mark.parametrize(
        ("sets", "libraries", "shared"),
        [
            (("duckdb", "a.duckdb"), ("duckdb", "a.duckdb"), True),
            (("duckdb", "a.duckdb"), ("postgres", "b.duckdb"), True),
            (("postgres", "a.duckdb"), ("duckdb", "./a.duckdb"), True),
            (("postgres", None), ("duckdb", None), True),
            (("postgres", "a.duckdb"), ("duckdb", "b.duckdb"), False),
            (("postgres", "a.duckdb"), ("postgres", "a.duckdb"), False),
        ],
        ids=["both", "only-sets", "only-libraries", "default-path", "other-file", "postgres"],
    )
    def test_one_warning_when_the_file_is_shared(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        sets: tuple[str, str | None],
        libraries: tuple[str, str | None],
        shared: bool,
    ) -> None:
        def _repository(kind: str, path: str | None) -> dict[str, Any]:
            return {"type": kind, "config": {"database_path": path} if path else {}}

        services, _ = self._create(
            monkeypatch,
            assets={
                "documentset_repository": _repository(*sets),
                "documentlibrary_repository": _repository(*libraries),
            },
        )

        assert services is not None
        warnings = [record.getMessage() for record in caplog.records if record.levelname == "WARNING"]
        assert ["shares its DuckDB file" in warning for warning in warnings] == [True] * shared
        assert "a.duckdb" not in caplog.text


class TestAgent:
    @pytest.mark.parametrize(
        ("enabled", "can_call_tools", "is_built", "messages"),
        [(True, True, True, 0), (True, False, False, 1), (False, True, False, 0)],
    )
    def test_agent_needs_the_setting_and_a_model_with_tools(
        self,
        monkeypatch: pytest.MonkeyPatch,
        logged: MagicMock,
        enabled: bool,
        can_call_tools: bool,
        is_built: bool,
        messages: int,
    ) -> None:
        bridge = MagicMock(can_call_tools=can_call_tools)
        monkeypatch.setattr(retrieval_factory, "InferenceBridge", MagicMock(return_value=bridge))

        services = _create(monkeypatch, {"enabled": True, "llm": _LLM, "agent": {"enabled": enabled}})

        assert services is not None
        assert services.search.has_agent == is_built
        assert logged.info.call_count == messages

    def test_agent_needs_a_model(self, monkeypatch: pytest.MonkeyPatch, logged: MagicMock) -> None:
        services = _create(monkeypatch, {"enabled": True, "agent": {"enabled": True}})

        assert services is not None
        assert not services.search.has_agent
        logged.info.assert_called_once()

    def test_agent_is_off_by_default(self, monkeypatch: pytest.MonkeyPatch, logged: MagicMock) -> None:
        monkeypatch.setattr(retrieval_factory, "InferenceBridge", MagicMock())

        services = _create(monkeypatch, {"enabled": True, "llm": _LLM})

        assert services is not None
        assert not services.search.has_agent
