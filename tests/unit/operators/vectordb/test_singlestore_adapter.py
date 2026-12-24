# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the SingleStore vector store adapter."""

import logging
from typing import Any
from unittest.mock import MagicMock, patch

import pyarrow as pa
import pytest

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.operators.vectordb.adapters.outbound.factories.vector_store_factory import VectorStoreFactory
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.adapter import SingleStoreAdapter
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.config import SingleStoreConfig
from docpipe.core.operators.vectordb.vectordb_operator import VectorDBOperator
from docpipe.core.orchestration.flow_validator import FlowValidator
from docpipe.exceptions.docpipe_exceptions import DocpipeException, FlowValidationException
from docpipe.utils.operators.vectordb_utils import generate_positional_pk

CLIENT = "docpipe.core.operators.vectordb.adapters.outbound.singlestore.client"
CONNECT_PATH = f"{CLIENT}.SingleStoreClient.connect"
DRIVER_CONNECT_PATH = f"{CLIENT}.singlestoredb.connect"


@pytest.fixture(autouse=True)
def _capture_docpipe_logs(caplog):
    """Attach caplog to the docpipe logger, which may not propagate once setup_logging has run."""
    docpipe_logger = logging.getLogger(DocpipeConstants.LOGGER_NAME)
    docpipe_logger.addHandler(caplog.handler)
    yield
    docpipe_logger.removeHandler(caplog.handler)


@pytest.fixture
def base_adapter_config() -> dict[str, Any]:
    return {
        "host": "localhost",
        "port": 3306,
        "database": "docs",
        "table_name": "chunks",
        "ssl_mode": "require",
        "available_features": {
            "doc_id_hash": {"type": "string"},
            "content": {"type": "string"},
            "embeddings": {"type": "vector"},
        },
        "feature_mappings": [
            {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
            {"feature_name": "content", "mapped_column_name": "text"},
            {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
        ],
    }


def _validate(adapter: SingleStoreAdapter) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    adapter.validate_configuration(errors=errors, warnings=warnings)
    return errors, warnings


def make_validator() -> FlowValidator:
    """Create a FlowValidator backed by the real python orchestrator."""
    from docpipe.core.orchestration.orchestrator_factory import OrchestratorFactory

    return FlowValidator(orchestrator=OrchestratorFactory.create_orchestrator(orchestrator_name="python"))


def vectordb_flow(*, provider_config: dict[str, Any]) -> dict[str, Any]:
    """Build a minimal ingest -> vectordb DAG for a singlestore node."""
    return {
        "dag": [
            {
                "id": "ingest-1",
                "name": "ingest",
                "operator": "ingest_source",
                "config": {"provider": "filesystem", "provider_config": {"paths": ["/tmp"]}},
                "input_edges": [],
                "output_edges": [{"node_id_ref": "vectordb-1"}],
            },
            {
                "id": "vectordb-1",
                "name": "vectordb",
                "operator": "vectordb",
                "config": {"provider": "singlestore", "provider_config": provider_config},
                "input_edges": [{"node_id_ref": "ingest-1"}],
                "output_edges": [],
            },
        ]
    }


def validation_error_text(*, flow: dict[str, Any]) -> str:
    """Run DAG validation and return all error messages joined (empty when valid)."""
    try:
        make_validator().validate_dag(flow_def=flow, global_config={})
    except FlowValidationException as exc:
        return " ".join(str(getattr(err, "message", err)) for err in exc.errors)
    return ""


def test_factory_registration_and_creation(base_adapter_config):
    """The factory lists singlestore and creates the adapter after one connection."""
    assert "singlestore" in VectorStoreFactory.list_adapters()
    with patch(CONNECT_PATH) as connect:
        adapter = VectorStoreFactory.create("singlestore", **base_adapter_config)
    assert isinstance(adapter, SingleStoreAdapter)
    connect.assert_called_once()


def test_get_config_schema():
    """The adapter publishes SingleStoreConfig."""
    assert SingleStoreAdapter.get_config_schema() is SingleStoreConfig


def test_missing_table_name_is_rejected_before_connecting(base_adapter_config):
    """A missing table_name fails with an actionable message and never connects."""
    cfg = {k: v for k, v in base_adapter_config.items() if k != "table_name"}
    with patch(CONNECT_PATH) as connect:
        with pytest.raises(DocpipeException) as exc_info:
            SingleStoreAdapter(**cfg)
    connect.assert_not_called()
    assert "table_name is not provided" in str(exc_info.value)
    assert exc_info.value.status_code == 400


def test_missing_database_is_rejected_before_connecting(base_adapter_config):
    """A missing database fails with an actionable message and never connects."""
    cfg = {k: v for k, v in base_adapter_config.items() if k != "database"}
    with patch(CONNECT_PATH) as connect:
        with pytest.raises(DocpipeException) as exc_info:
            SingleStoreAdapter(**cfg)
    connect.assert_not_called()
    assert "database is not provided" in str(exc_info.value)


def test_invalid_table_name_is_rejected(base_adapter_config):
    """The naming rule is reported with its explanation."""
    with patch(CONNECT_PATH) as connect:
        with pytest.raises(DocpipeException) as exc_info:
            SingleStoreAdapter(**{**base_adapter_config, "table_name": "my-table"})
    connect.assert_not_called()
    assert "start with a letter or underscore" in str(exc_info.value)


def test_password_with_ssl_disabled_is_rejected(base_adapter_config):
    """Credentials over an unencrypted connection are refused, without echoing the password."""
    with patch(CONNECT_PATH) as connect:
        with pytest.raises(DocpipeException) as exc_info:
            insecure = {**base_adapter_config, "ssl_mode": "disable"}
            insecure["password"] = "plain-secret-1"  # pragma: allowlist secret
            SingleStoreAdapter(**insecure)
    connect.assert_not_called()
    assert "must not be sent over an unencrypted connection" in str(exc_info.value)
    assert "plain-secret-1" not in str(exc_info.value)


def test_unset_env_password_is_rejected(base_adapter_config, monkeypatch):
    """An unset environment reference is reported by field, not by variable name."""
    monkeypatch.delenv("S2_UNSET_PASSWORD", raising=False)
    with pytest.raises(DocpipeException) as exc_info:
        SingleStoreAdapter(**{**base_adapter_config, "password": "${S2_UNSET_PASSWORD}"})
    assert "password references an environment variable that is not set" in str(exc_info.value)
    assert "S2_UNSET_PASSWORD" not in str(exc_info.value)


def test_extra_injected_keys_are_ignored(base_adapter_config):
    """Operator-injected keys such as schema_template_path do not break construction and warn at validation."""
    with patch(CONNECT_PATH):
        adapter = SingleStoreAdapter(**{**base_adapter_config, "schema_template_path": "/x.json"})
    _, warnings = _validate(adapter)
    assert any("schema_template_path" in w for w in warnings)


def test_password_from_environment_reaches_the_driver(base_adapter_config, monkeypatch):
    """A $VAR password authenticates with the variable's value and is registered for redaction."""
    monkeypatch.setenv("S2_TEST_PASSWORD", "env-secret-value")
    with patch(DRIVER_CONNECT_PATH, return_value=MagicMock()) as connect:
        adapter = SingleStoreAdapter(**{**base_adapter_config, "password": "$S2_TEST_PASSWORD"})
    assert connect.call_args.kwargs["password"] == "env-secret-value"  # pragma: allowlist secret
    assert "env-secret-value" in adapter.batch_processor.secrets
    adapter.close()


def test_secret_never_appears_in_errors_or_logs(base_adapter_config, monkeypatch, caplog):
    """A connection error echoing the password is redacted in the exception and the logs."""
    monkeypatch.setenv("S2_TEST_PASSWORD", "super-secret-token-12345")
    with patch(DRIVER_CONNECT_PATH, side_effect=RuntimeError("Access denied using super-secret-token-12345")):
        with caplog.at_level(logging.DEBUG):
            with pytest.raises(DocpipeException) as exc_info:
                SingleStoreAdapter(**{**base_adapter_config, "password": "$S2_TEST_PASSWORD"})
    assert "super-secret-token-12345" not in str(exc_info.value)
    assert "super-secret-token-12345" not in caplog.text


def test_vault_placeholder_defers_the_connection_during_flow_validation(base_adapter_config):
    """A vault:// placeholder is not used to connect while a flow is validated."""
    cfg = {
        **base_adapter_config,
        "password": DocpipeConstants.VAULT_PLACEHOLDER,
        DocpipeConstants.VALIDATING_FLOW: True,
    }
    with patch(CONNECT_PATH) as connect:
        adapter = SingleStoreAdapter(**cfg)
    connect.assert_not_called()
    assert adapter.client_manager is None
    assert adapter.index_exists() is False
    assert adapter.get_document_count() == 0
    assert adapter.get_chunk_ids_for_documents(["f1"]) == {}
    adapter.close()

    cfg[DocpipeConstants.VALIDATING_FLOW] = False
    with patch(CONNECT_PATH) as connect:
        SingleStoreAdapter(**cfg)
    connect.assert_called_once()


def test_invalid_config_during_flow_validation_opens_no_connection(base_adapter_config):
    """An unparsable provider_config is deferred to validate() while validating a flow."""
    cfg = {k: v for k, v in base_adapter_config.items() if k != "table_name"}
    cfg[DocpipeConstants.VALIDATING_FLOW] = True
    with patch(CONNECT_PATH) as connect:
        adapter = SingleStoreAdapter(**cfg)
    connect.assert_not_called()
    assert adapter.client_manager is None


def test_flow_validator_reports_missing_table_name_without_connecting():
    """FlowValidator surfaces the field message for a singlestore node and does not connect."""
    with patch(CONNECT_PATH) as connect:
        error_text = validation_error_text(flow=vectordb_flow(provider_config={"database": "docs"}))
    connect.assert_not_called()
    assert "table_name is not provided" in error_text


def test_flow_validator_accepts_vault_password_without_connecting():
    """A vault:// password validates without a live connection."""
    provider_config = {
        "database": "docs",
        "table_name": "chunks",
        "password": "vault://hashicorp/singlestore/password",  # pragma: allowlist secret
    }
    with patch(CONNECT_PATH) as connect:
        error_text = validation_error_text(flow=vectordb_flow(provider_config=provider_config))
    assert error_text == ""
    connect.assert_not_called()


def test_exception_after_connect_closes_the_connection(base_adapter_config):
    """A failure while building the managers closes the connection."""
    connection = MagicMock()
    with patch(DRIVER_CONNECT_PATH, return_value=connection):
        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.singlestore.adapter.SingleStoreIndexManager",
            side_effect=RuntimeError("IndexManager failed"),
        ):
            with pytest.raises(RuntimeError, match="IndexManager failed"):
                SingleStoreAdapter(**base_adapter_config)
    connection.close.assert_called_once()


def test_close_is_idempotent(base_adapter_config):
    """Closing twice closes the driver connection once."""
    connection = MagicMock()
    with patch(DRIVER_CONNECT_PATH, return_value=connection):
        adapter = SingleStoreAdapter(**base_adapter_config)
    adapter.close()
    adapter.close()
    connection.close.assert_called_once()


def test_docpipe_exception_from_adapter_is_not_rewrapped(base_adapter_config):
    """Factory and operator re-raise the adapter's DocpipeException unchanged."""
    cfg = {k: v for k, v in base_adapter_config.items() if k not in ("available_features", "feature_mappings")}
    cfg["table_name"] = "bad-name"
    with patch(CONNECT_PATH) as connect:
        with pytest.raises(DocpipeException) as exc_info:
            VectorStoreFactory.create("singlestore", **cfg)
        assert exc_info.value.status_code == 400
        assert "Failed to create vector store adapter" not in str(exc_info.value)
        with pytest.raises(DocpipeException) as op_exc:
            VectorDBOperator(config={"provider": "singlestore", "provider_config": cfg})
        assert op_exc.value.status_code == 400
    connect.assert_not_called()


class TestMappingValidation:
    """validate_configuration reports mapping problems without blocking construction."""

    def _adapter(self, base_adapter_config, **overrides):
        with patch(CONNECT_PATH):
            return SingleStoreAdapter(**{**base_adapter_config, **overrides})

    def test_valid_mappings_have_no_errors(self, base_adapter_config):
        errors, warnings = _validate(self._adapter(base_adapter_config))
        assert errors == []
        assert warnings == []

    def test_invalid_column_name_is_reported(self, base_adapter_config):
        mappings = [*base_adapter_config["feature_mappings"], {"feature_name": "x", "mapped_column_name": "bad-col"}]
        adapter = self._adapter(base_adapter_config, feature_mappings=mappings)
        errors, _ = _validate(adapter)
        assert any("bad-col" in e for e in errors)

    def test_pk_misuse_is_reported(self, base_adapter_config):
        mappings = [{"feature_name": "content", "mapped_column_name": "pk"}]
        errors, _ = _validate(self._adapter(base_adapter_config, feature_mappings=mappings))
        assert any("'pk'" in e for e in errors)

    def test_sparse_requires_content_mapping(self, base_adapter_config):
        mappings = [m for m in base_adapter_config["feature_mappings"] if m["feature_name"] != "content"]
        adapter = self._adapter(base_adapter_config, feature_mappings=mappings, add_sparse_vector=True)
        errors, _ = _validate(adapter)
        assert any("content feature is required" in e for e in errors)

    def test_sparse_accepts_custom_doc_column_mapping(self, base_adapter_config):
        mappings = [
            {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
            {"feature_name": "body", "mapped_column_name": "body"},
            {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
        ]
        adapter = self._adapter(
            base_adapter_config,
            feature_mappings=mappings,
            doc_column="body",
            add_sparse_vector=True,
        )
        errors, _ = _validate(adapter)
        assert errors == []

    def test_acl_mapping_is_dropped_with_warning(self, base_adapter_config):
        mappings = [
            *base_adapter_config["feature_mappings"],
            {"feature_name": "allowed_users", "mapped_column_name": "acl"},
        ]
        adapter = self._adapter(base_adapter_config, feature_mappings=mappings)
        _, warnings = _validate(adapter)
        assert any("allowed_users" in w for w in warnings)
        assert all(m["feature_name"] != "allowed_users" for m in adapter.feature_mappings)

    def test_create_index_raises_on_mapping_errors(self, base_adapter_config):
        mappings = [{"feature_name": "content", "mapped_column_name": "pk"}]
        adapter = self._adapter(base_adapter_config, feature_mappings=mappings)
        with pytest.raises(DocpipeException):
            adapter.create_index(dimension_mapping={"embeddings": 4})
        with pytest.raises(DocpipeException):
            adapter.validate_existing_schema(dimension_mapping={"embeddings": 4})


class TestPortDelegation:
    """The adapter delegates to its managers."""

    @pytest.fixture
    def adapter(self, base_adapter_config):
        with patch(CONNECT_PATH):
            adapter = SingleStoreAdapter(**base_adapter_config)
        adapter.index_manager = MagicMock()
        adapter.batch_processor = MagicMock()
        return adapter

    def test_create_index_and_validate(self, adapter):
        adapter.create_index(dimension_mapping={"embeddings": 4})
        adapter.index_manager.create_table.assert_called_once_with(dimension_mapping={"embeddings": 4})
        adapter.validate_existing_schema(dimension_mapping={"embeddings": 4})
        adapter.index_manager.validate_existing_table.assert_called_once_with(dimension_mapping={"embeddings": 4})

    def test_index_exists(self, adapter):
        adapter.index_manager.table_exists.return_value = True
        assert adapter.index_exists() is True

    def test_index_documents_combines_failures(self, adapter):
        adapter.batch_processor.create_batches.return_value = (["b"], [{"index": {"_id": "p1"}}])
        adapter.batch_processor.process_batches.return_value = (3, [{"index": {"_id": "p2"}}])
        assert adapter.index_documents([("p", {})]) == (3, [{"index": {"_id": "p1"}}, {"index": {"_id": "p2"}}])

    def test_delete_count_and_queries(self, adapter):
        adapter.batch_processor.delete_documents_by_ids.return_value = (2, 0)
        adapter.batch_processor.get_document_count.return_value = 9
        adapter.batch_processor.get_chunk_ids_for_documents.return_value = {"f": ["a", "b"]}
        adapter.batch_processor.query_by_doc_names.return_value = [{"document_name": "x"}]
        assert adapter.delete_documents_by_ids(["a", "b"]) == (2, 0)
        assert adapter.get_document_count() == 9
        assert adapter.get_chunk_ids_for_documents(["f"]) == {"f": {"a", "b"}}
        assert adapter.query_by_doc_names(["x"], fields=["document_name"]) == [{"document_name": "x"}]

    def test_generate_chunk_pk_is_positional(self, adapter):
        pk = adapter.generate_chunk_pk(file_id="f1", chunk_index=2, chunk_content="ignored")
        assert pk == generate_positional_pk(file_id="f1", chunk_index=2)

    def test_dimension_detection(self, adapter):
        table = pa.table({"embeddings": [[0.1, 0.2, 0.3]]})
        assert adapter.detect_vector_dimension(table=table) == 3
        assert adapter.detect_all_vector_dimensions(table, vector_columns=["embeddings"]) == {"embeddings": 3}

    def test_refresh_index_is_a_noop(self, adapter):
        adapter.refresh_index()


class TestValidateVectorFeatureTypes:
    """Binary vector features are rejected."""

    def test_rejects_binary_vector_feature(self):
        with pytest.raises(DocpipeException, match=r"SingleStore Error: Binary vector features.*embeddings"):
            SingleStoreAdapter.validate_vector_feature_types(feature_types={"embeddings": "vector_binary"})

    def test_accepts_dense_and_sparse(self):
        SingleStoreAdapter.validate_vector_feature_types(
            feature_types={"embeddings": "vector", "sparse_embeddings": "vector_sparse", "content": "string"}
        )


def test_adapter_without_managers_is_inert():
    """A deferred adapter answers port calls with empty values."""
    adapter = SingleStoreAdapter(
        database="docs", table_name="chunks", **{DocpipeConstants.VALIDATING_FLOW: True, "ssl_mode": "bad"}
    )
    assert adapter.index_documents([("p", {})]) == (0, [])
    assert adapter.delete_documents_by_ids(["p"]) == (0, 0)
    assert adapter.query_by_doc_names(["x"]) == []
    adapter.create_index(dimension_mapping={"embeddings": 4})
    adapter.validate_existing_schema(dimension_mapping={"embeddings": 4})
