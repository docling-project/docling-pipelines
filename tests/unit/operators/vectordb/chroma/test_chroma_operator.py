# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for Chroma through VectorDBOperator: registration, validation, runs, lineage and the sample flow."""

import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pyarrow as pa
import pytest

from docpipe.core import incremental_metadata
from docpipe.core.constants.constants import DocpipeConstants, ExecutionStatus
from docpipe.core.lineage.dataset_naming import get_dataset_info
from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import ChromaConfig
from docpipe.core.operators.vectordb.vectordb_operator import VectorDBOperator
from docpipe.exceptions.docpipe_exceptions import DocpipeException, FlowExecutionFailedException
from docpipe.integrations.secrets.resolver import SecretErrorCategory, SecretResolutionError, resolve_node_config
from docpipe.integrations.secrets.secret_provider import clear_providers, register_provider
from docpipe.integrations.secrets.secret_value import SecretValue
from docpipe.lib.docpipe_flow_manager import DocpipeFlowManager
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader

from .conftest import FEATURES, MAPPINGS
from .fakes import ChromaAuthError, FakeServer

_SAMPLE_FLOW = Path(__file__).parents[5] / "sample_flows" / "vectordb" / "chroma_integration.json"
_REFERENCE = "vault://hashicorp/app/chroma#key"
_SECOND_VECTOR = {**FEATURES, "second": {"type": "vector", "available_for_vector_db": True}}
_BINARY_VECTOR = {"bits": {"type": "vector_binary", "available_for_vector_db": True}}


def _operator(*, provider_config: dict[str, Any] | None = None, **overrides: Any) -> VectorDBOperator:
    return VectorDBOperator(
        {
            "provider": "chroma",
            "provider_config": {"collection_name": "docs", **(provider_config or {})},
            "available_features": dict(FEATURES),
            "feature_mappings": list(MAPPINGS),
            **overrides,
        }
    )


def _problems(operator: VectorDBOperator) -> tuple[str, str]:
    """Validate and return the errors and warnings, each as one text."""
    errors: list[str] = []
    warnings: list[str] = []
    operator.validate(errors=errors, warnings=warnings, available_features=list(FEATURES))
    return "\n".join(errors), "\n".join(warnings)


def _table(*, chunk_count: int) -> pa.Table:
    return pa.table(
        {
            "doc_id_hash": ["h1"],
            "id": ["a.pdf"],
            "name": ["a.pdf"],
            "content": ["whole text"],
            "chunked_content": [[{"chunk": f"text {n}"} for n in range(chunk_count)]],
            "embeddings": [[[0.1, 0.2, 0.3]] * chunk_count],
        }
    )


@pytest.fixture
def soft_deleted(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Return an incremental metadata service that reports ``a.pdf`` as soft-deleted."""
    service = MagicMock()
    service.get_soft_deleted_doc_ids.return_value = ["a.pdf"]
    monkeypatch.setattr(incremental_metadata, "get_incremental_update_service", lambda: service)
    return service


# --- Registration ---


@pytest.mark.usefixtures("no_sdk")
def test_metadata_does_not_need_the_client() -> None:
    metadata = VectorDBOperator.get_metadata()
    assert "chroma" in metadata["attributes"]["provider"]["valid_values"]
    schema = VectorDBOperator._get_vectordb_provider_schemas()["chroma"]["properties"]
    assert schema["api_key"]["sensitive"] is True
    assert "available_features" not in schema
    assert "chroma" in str(metadata["attributes"]["provider_config"])
    secret_fields = VectorDBOperator._get_secret_fields_by_provider()["provider"]["chroma"]
    assert secret_fields == ["provider_config.api_key", "provider_config.host"]


@pytest.mark.usefixtures("no_sdk")
def test_missing_client_is_named() -> None:
    with pytest.raises(DocpipeException, match=r"missing optional dependencies.*chromadb"):
        _operator()


# --- Validation ---


def test_valid_flow_connects_and_gives_the_client_back(server: FakeServer) -> None:
    operator = _operator(validating_flow=True)
    assert _problems(operator) == ("", "")
    assert len(server.clients) == 1
    assert operator.adapter._lease._released  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"provider_config": {"port": 0, "batch_size": 1001}}, ["port", "batch_size"]),
        ({"add_sparse_vector": True}, ["dense vectors only"]),
        ({"available_features": _SECOND_VECTOR}, ["embeddings, second"]),
        ({"available_features": _BINARY_VECTOR}, ["bits"]),
        ({"feature_mappings": [{"feature_name": "name", "mapped_column_name": "#x"}]}, ["'#x'"]),
    ],
)
@pytest.mark.parametrize("with_reference", [False, True])
def test_invalid_settings_are_reported_without_connecting(
    server: FakeServer, overrides: dict[str, Any], expected: list[str], with_reference: bool
) -> None:
    provider_config = dict(overrides.get("provider_config", {}))
    if with_reference:
        provider_config |= {"auth_type": "token", "api_key": DocpipeConstants.VALIDATION_SECRET_SENTINEL}
    errors, _ = _problems(_operator(**{**overrides, "provider_config": provider_config}, validating_flow=True))
    for text in expected:
        assert text in errors
    assert server.clients == []


@pytest.mark.parametrize(
    ("types", "expected"),
    [
        ({"embeddings": "vector", "name": "string"}, ""),
        ({"embeddings": "vector", "bits": "vector_binary"}, "bits"),
        ({"embeddings": "vector", "second": "vector"}, "embeddings, second"),
    ],
)
@pytest.mark.parametrize("with_reference", [False, True])
def test_features_that_the_flow_validator_knows(
    server: FakeServer, types: dict[str, str], expected: str, with_reference: bool
) -> None:
    """The flow validator passes the types of the features, and no ``available_features``."""
    known = {"available_features": {}, DocpipeConstants.VALIDATION_FEATURE_TYPES: types}
    provider_config = {"host": DocpipeConstants.VALIDATION_SECRET_SENTINEL} if with_reference else {}
    errors, _ = _problems(_operator(validating_flow=True, provider_config=provider_config, **known))
    assert expected in errors
    assert bool(errors) is bool(expected)


def test_ignored_settings_give_warnings(server: FakeServer) -> None:
    mappings = [*MAPPINGS, {"feature_name": "allowed_users", "mapped_column_name": "acl"}]
    errors, warnings = _problems(_operator(feature_mappings=mappings, schema_template_path="x.json"))
    assert errors == ""
    assert "allowed_users" in warnings
    assert "schema_template_path" in warnings


def test_adapter_of_an_invalid_configuration_refuses_to_work(server: FakeServer) -> None:
    adapter = _operator(provider_config={"port": 0}, validating_flow=True).adapter
    for action in (adapter.index_exists, adapter.get_document_count):
        with pytest.raises(DocpipeException, match="invalid") as error:
            action()
        assert error.value.status_code == 400
    adapter.close()


# --- Runs ---


def test_reingest_removes_surplus_chunks(server: FakeServer) -> None:
    _, metadata = _operator().transform(_table(chunk_count=10))
    assert metadata["chunks_indexed_successfully"] == 10
    _, metadata = _operator().transform(_table(chunk_count=6))
    assert (metadata["chunks_indexed_successfully"], metadata["failed_docs_count"]) == (6, 0)
    assert server.collections["docs"].count() == 6
    assert len(server.clients) == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"add_sparse_vector": True},
        {"available_features": _SECOND_VECTOR},
        {"available_features": _BINARY_VECTOR},
        {"feature_mappings": [{"feature_name": "name", "mapped_column_name": "pk"}]},
    ],
)
def test_unsupported_run_fails_before_the_soft_delete_cleanup(
    server: FakeServer, soft_deleted: MagicMock, overrides: dict[str, Any]
) -> None:
    with pytest.raises(DocpipeException) as error:
        _operator(job_id="job", **overrides).transform(_table(chunk_count=1))
    assert error.value.status_code == 400
    assert soft_deleted.mock_calls == []
    assert server.calls == []


@pytest.mark.parametrize("case", ["no document ID column", "no vector feature"])
def test_unusable_input_fails_the_node(server: FakeServer, case: str) -> None:
    table = _table(chunk_count=1)
    features = dict(FEATURES)
    if case == "no document ID column":
        table = table.drop_columns(["doc_id_hash"])
    else:
        del features["embeddings"]
    tables, metadata = _operator(available_features=features).transform(table)
    assert tables == [table]
    assert metadata["node_status"] == ExecutionStatus.FAILED.value
    assert server.requests("upsert") == []


def _refuse_deletion(ids: list[str]) -> None:
    raise ChromaAuthError("refused")


def test_failed_soft_delete_cleanup_rolls_back_and_fails(server: FakeServer, soft_deleted: MagicMock) -> None:
    _operator().transform(_table(chunk_count=2))
    server.on_delete = _refuse_deletion
    operator = _operator(job_id="job")
    operator.job_id = "job"
    with pytest.raises(FlowExecutionFailedException):
        operator.transform(_table(chunk_count=2))
    soft_deleted.unmark_soft_deleted_docs.assert_called_once_with(job_id="job")
    assert server.collections["docs"].count() == 2


def test_soft_deleted_document_is_removed(server: FakeServer, soft_deleted: MagicMock) -> None:
    _operator().transform(_table(chunk_count=2))
    operator = _operator()
    operator.job_id = "job"
    operator.transform(_table(chunk_count=2).slice(0, 0))
    assert server.collections["docs"].count() == 0
    soft_deleted.unmark_soft_deleted_docs.assert_not_called()


def test_failed_stale_cleanup_only_warns(server: FakeServer, caplog: pytest.LogCaptureFixture) -> None:
    _operator().transform(_table(chunk_count=10))
    server.on_delete = _refuse_deletion
    with caplog.at_level(logging.WARNING):
        _, metadata = _operator().transform(_table(chunk_count=6))
    assert metadata["chunks_indexed_successfully"] == 6
    warning = next(text for text in caplog.messages if "Stale PK cleanup failed" in text)
    assert "4" in warning


# --- Secrets ---


@pytest.mark.parametrize("mask_host", [True, False])
def test_connection_error_names_the_host_unless_it_is_a_secret(server: FakeServer, mask_host: bool) -> None:
    def refuse() -> None:
        raise httpx.ConnectError("refused")

    server.on_connect = refuse
    host = SecretValue(value="chroma.internal") if mask_host else "chroma.internal"
    with pytest.raises(DocpipeException) as error:
        _operator(provider_config={"host": host})
    assert error.value.status_code == 503
    assert ("chroma.internal" in str(error.value)) is not mask_host
    assert ":8000" in str(error.value)


def test_key_reference_needs_an_allowed_host() -> None:
    """The key is never fetched, let alone sent, for a literal host outside the policy."""
    provider = MagicMock()
    provider.get_secret.return_value = {"key": "s3cret"}
    clear_providers()
    register_provider(name="hashicorp", provider=provider)
    DocpipeConfigLoader._config = {
        "secrets": {"vault": {"allowed_paths": ["hashicorp:**"], "allowed_destinations": ["*.example.com"]}}
    }
    config = {
        "provider": "chroma",
        "provider_config": {"collection_name": "docs", "host": "chroma.evil.test", "api_key": _REFERENCE},
    }
    try:
        with pytest.raises(SecretResolutionError) as error:
            resolve_node_config(node_name="store", operator_class=VectorDBOperator, config=config)
    finally:
        DocpipeConfigLoader.reset()
        clear_providers()
    assert error.value.category == SecretErrorCategory.NOT_PERMITTED
    assert "provider_config.host" in str(error.value)
    assert provider.mock_calls == []


# --- Lineage and sample flow ---


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ({"host": "chroma.example.com"}, ("chroma://chroma.example.com:8000", "default_tenant.default_database.docs")),
        ({"host": "::1"}, ("chroma://[::1]:8000", "default_tenant.default_database.docs")),
        (
            {
                "connection_type": "cloud",
                "api_key": "s3cret",  # pragma: allowlist secret
                "tenant": "acme",
                "database": "prod",
            },  # pragma: allowlist secret
            ("chroma://api.trychroma.com:443", "acme.prod.docs"),
        ),
    ],
)
def test_lineage_name(config: dict[str, Any], expected: tuple[str, str]) -> None:
    assert get_dataset_info(dataset_type="chroma", config={"collection_name": "docs", **config}) == expected


def test_sample_flow(server: FakeServer) -> None:
    flow = json.loads(_SAMPLE_FLOW.read_text(encoding="utf-8"))
    config = next(node["config"] for node in flow["flow"] if node["type"] == "vectordb")
    assert set(config["provider_config"]) <= set(ChromaConfig.model_fields)  # unknown keys are ignored otherwise
    assert _problems(VectorDBOperator({**config, "available_features": dict(FEATURES)})) == ("", "")

    node = {"type": "vectordb", "name": "store", "config": config}
    flow = {"flow_name": "chroma", "global_config": {"storage": "in-memory"}, "flow": [node]}
    result = DocpipeFlowManager(flow_def=flow, configure_logging=False).validate()
    single_node_alerts = ("INGEST_OPERATOR_MISPLACED", "DISJOINT_OPERATORS_DETECTED", "GENERATE_OUTPUT_MISSING")
    assert [error for error in result["errors"] if not any(code in str(error) for code in single_node_alerts)] == []
