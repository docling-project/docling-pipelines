# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the typed ``retrieval`` configuration."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from docpipe.core.retrieval.factories.config import RetrievalConfig
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader

_EXAMPLE_FILE = Path(__file__).parents[5] / "docling-pipelines-config.yaml.example"
_LLM = {"provider": "litellm", "model_id": "m"}


def _stores(vector_stores: Any) -> dict[str, dict[str, dict[str, Any]]]:
    return RetrievalConfig.model_validate({"vector_stores": vector_stores}).vector_stores


@pytest.fixture
def fresh_loader() -> Iterator[None]:
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()


@pytest.mark.usefixtures("fresh_loader")
class TestLoad:
    def test_example_file_matches_the_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(_EXAMPLE_FILE))

        config = RetrievalConfig.load()

        assert config == RetrievalConfig.model_validate({"embeddings": {"default_provider": "litellm"}})
        assert (config.enabled, config.vector_stores, config.embeddings.allowed_models) == (False, {}, {})

    def test_missing_file_leaves_retrieval_disabled(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(tmp_path / "missing.yaml"))

        assert RetrievalConfig.load() == RetrievalConfig()


@pytest.mark.parametrize(
    "block",
    [
        {"default_limit": 0},
        {"default_limit": 101},
        {"max_document_sets": 0},
        {"max_concurrent_searches": 0},
        {"search_timeout_seconds": 0},
        {"vector": {"reranker": "cross_encoder"}},
        {"vector": {"reranker": {"provider": "cross_encoder"}}},
        {"vector": {"reranker": {"provider": "cohere", "model_id": "m"}}},
        {"cache": {"ttl_seconds": 0}},
        {"async_queue": {"max_depth": 0}},
        {"agent": {"max_llm_calls": 1}},
        {"agent": {"max_tool_calls": 0}},
        {"agent": {"timeout_seconds": 10}},
        {"agent": {"max_result_characters": 10}},
        {"agent": {"max_concurrent_runs": 0}},
        {"llm": {"provider": "litellm"}},
        {"synthesis": {"max_sql_rows": 0}},
        {"sql": {"timeout_seconds": 0}},
        {"sql": {"timeout_seconds": float("inf")}},
        {"sql": {"interrupt_grace_seconds": 0}},
        {"sql": {"lock_timeout_seconds": -1}},
        {"sql": {"max_retries": -1}},
        {"sql": {"max_rows": 0}},
        {"sql": {"threads": 0}},
        {"sql": {"threads": "2; SET lock_configuration = false"}},
        {"sql": {"max_memory": "512"}},
        {"sql": {"max_memory": "0MB"}},
        {"sql": {"max_memory": "512MB\n"}},
        {"sql": {"max_memory": "1GB'; SET threads = 64; --"}},
    ],
)
def test_out_of_range_values_are_rejected(block: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        RetrievalConfig.model_validate(block)


@pytest.mark.parametrize("allowed_models", ["*", ["a"], {"litellm": "a"}, {"litellm": [1]}, {"litellm": None}])
def test_malformed_allowed_models_is_rejected(allowed_models: Any) -> None:
    with pytest.raises(ValidationError):
        RetrievalConfig.model_validate({"embeddings": {"allowed_models": allowed_models}})


def test_sql_defaults() -> None:
    config = RetrievalConfig()

    assert config.sql.model_dump() == {
        "enabled": False,
        "timeout_seconds": 15,
        "interrupt_grace_seconds": 5,
        "lock_timeout_seconds": 5,
        "max_retries": 2,
        "max_rows": 1000,
        "max_memory": "512MB",
        "threads": 2,
    }
    assert config.synthesis.max_sql_rows == 50


@pytest.mark.parametrize(
    ("sql_enabled", "llm", "expected"),
    [(True, _LLM, True), (True, None, False), (False, _LLM, False)],
)
def test_sql_needs_the_switch_and_a_model(sql_enabled: bool, llm: dict[str, str] | None, expected: bool) -> None:
    config = RetrievalConfig.model_validate({"sql": {"enabled": sql_enabled}, "llm": llm})
    assert config.sql_enabled is expected


class TestConnections:
    def test_flat_block_is_the_default_connection(self) -> None:
        block = {"host": "localhost", "port": 9200}

        assert _stores({"opensearch": block}) == {"opensearch": {"default": block}}

    def test_nested_block_keeps_its_names(self) -> None:
        block = {"os-eu": {"host": "eu"}, "default": {"host": "us"}}

        assert _stores({"opensearch": block}) == {"opensearch": block}

    def test_empty_block_has_no_connection(self) -> None:
        assert _stores({"opensearch": {}}) == {"opensearch": {}}

    @pytest.mark.parametrize(
        "vector_stores",
        [
            "opensearch",
            {"opensearch": "localhost"},
            {"opensearch": {"host": "localhost", "os-eu": {"host": "eu"}}},
            {"opensearch": {"eu cluster": {"host": "eu"}}},
            {"opensearch": {"https://host": {"host": "eu"}}},
            {"opensearch": {"a" * 65: {"host": "eu"}}},
        ],
        ids=["not-a-map", "scalar-block", "mixed", "space-in-name", "url-as-name", "long-name"],
    )
    def test_malformed_blocks_are_rejected(self, vector_stores: Any) -> None:
        with pytest.raises(ValidationError):
            _stores(vector_stores)

    def test_error_and_repr_hold_no_configured_value(self) -> None:
        secrets = {"opensearch": {"https://admin:hunter2@host": {"password": "hunter2"}}}  # pragma: allowlist secret
        with pytest.raises(ValidationError) as error:
            _stores(secrets)
        config = RetrievalConfig.model_validate(
            {
                "vector_stores": {"opensearch": {"password": "hunter2"}},  # pragma: allowlist secret
                "embeddings": {"providers": {"litellm": {"api_key": "hunter2"}}},  # pragma: allowlist secret
                "llm": {
                    "provider": "litellm",
                    "model_id": "m",
                    "provider_config": {"api_key": "hunter2"},  # pragma: allowlist secret
                },
            }
        )

        assert "hunter2" not in str(error.value)
        assert "hunter2" not in repr(config)


class TestPlaceholders:
    def test_whole_value_is_replaced(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("OS_PASSWORD", "from-env")

        assert _stores({"opensearch": {"password": "${OS_PASSWORD}"}}) == {
            "opensearch": {"default": {"password": "from-env"}}  # pragma: allowlist secret
        }

    @pytest.mark.parametrize("value", ["$SECRET", "SECRET", "${SECRET:-x}", "a${SECRET}", "${SECRET}\n", "${1SECRET}"])
    def test_any_other_form_is_literal(self, monkeypatch: pytest.MonkeyPatch, value: str) -> None:
        monkeypatch.setenv("SECRET", "from-env")

        assert _stores({"opensearch": {"password": value}})["opensearch"]["default"]["password"] == value

    def test_unset_variable_removes_only_its_own_connection(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("UNSET_PASSWORD", raising=False)
        block = {"a": {"password": "${UNSET_PASSWORD}"}, "b": {"host": "b"}}

        assert _stores({"opensearch": block, "milvus": {"host": "m"}}) == {
            "opensearch": {"b": {"host": "b"}},
            "milvus": {"default": {"host": "m"}},
        }

    def test_model_provider_settings(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An unset key stays in place, so the client does not fall back to another key in the environment."""
        monkeypatch.setenv("SET_KEY", "from-env")
        monkeypatch.delenv("UNSET_KEY", raising=False)
        settings = {"api_key": "${SET_KEY}", "project_id": "${UNSET_KEY}", "timeout": 5}
        expected = {"api_key": "from-env", "project_id": "${UNSET_KEY}", "timeout": 5}  # pragma: allowlist secret

        config = RetrievalConfig.model_validate(
            {
                "embeddings": {"providers": {"watsonx": settings}},
                "llm": {"provider": "watsonx", "model_id": "m", "provider_config": settings},
            }
        )

        assert config.embeddings.providers == {"watsonx": expected}
        assert config.llm is not None
        assert config.llm.provider_config == expected
