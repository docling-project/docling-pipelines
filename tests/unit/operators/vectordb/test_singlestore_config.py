# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for SingleStoreConfig."""

import pytest
from pydantic import ValidationError

from docpipe.core.operators.vectordb.adapters.outbound.singlestore.config import (
    ADAPTER_NAME,
    PLAINTEXT_CREDENTIALS_ERROR,
    SingleStoreConfig,
)
from docpipe.utils.infrastructure.exception_sanitizer import format_pydantic_errors


def _config(**overrides: object) -> SingleStoreConfig:
    """Build a valid config with optional overrides."""
    return SingleStoreConfig.model_validate({"database": "docs", "table_name": "chunks", **overrides})


class TestSingleStoreConfig:
    """Validation, defaults, and secret handling for the SingleStore provider config."""

    def test_adapter_name(self) -> None:
        """The adapter name matches the provider value used in flows."""
        assert ADAPTER_NAME == "singlestore"

    def test_defaults(self) -> None:
        """Every optional field has the documented default."""
        cfg = _config()
        assert cfg.host == "localhost"
        assert cfg.port == 3306
        assert cfg.user == "root"
        assert cfg.password is None
        assert cfg.ssl_mode == "require"
        assert cfg.ssl_ca is None
        assert cfg.index_type == "hnsw_flat"
        assert cfg.distance_metric == "dot_product"
        assert cfg.batch_size == 100
        assert cfg.timeout_connect == 10
        assert cfg.timeout_query == 60

    def test_secret_fields(self) -> None:
        """Only the password is a secret-capable key."""
        assert SingleStoreConfig.SECRET_FIELDS == ("password",)

    def test_extra_keys_are_ignored(self) -> None:
        """Operator-injected keys such as available_features do not fail validation."""
        cfg = _config(available_features=[], add_sparse_vector=True, validating_flow=True)
        assert cfg.table_name == "chunks"

    def test_missing_table_name_is_rejected(self) -> None:
        """table_name is required and the error names the field."""
        with pytest.raises(ValidationError) as exc_info:
            SingleStoreConfig.model_validate({"database": "docs"})
        assert any(error["loc"] == ("table_name",) for error in exc_info.value.errors())

    def test_missing_database_is_rejected(self) -> None:
        """database is required and the error names the field."""
        with pytest.raises(ValidationError) as exc_info:
            SingleStoreConfig.model_validate({"table_name": "chunks"})
        assert any(error["loc"] == ("database",) for error in exc_info.value.errors())

    @pytest.mark.parametrize("name", ["my-table", "my table", "1table", "tab;le", "a" * 65, ""])
    def test_invalid_table_name_is_rejected(self, *, name: str) -> None:
        """Table names must be plain SQL identifiers."""
        with pytest.raises(ValidationError) as exc_info:
            _config(table_name=name)
        assert "start with a letter or underscore" in str(exc_info.value)

    @pytest.mark.parametrize("name", ["db-1", "my db", "db`x"])
    def test_invalid_database_name_is_rejected(self, *, name: str) -> None:
        """Database names must be plain SQL identifiers."""
        with pytest.raises(ValidationError) as exc_info:
            _config(database=name)
        assert any(error["loc"] == ("database",) for error in exc_info.value.errors())

    @pytest.mark.parametrize("name", ["chunks", "_chunks", "Chunks_2", "a" * 64])
    def test_valid_identifiers_are_accepted(self, *, name: str) -> None:
        """Letters, digits, and underscores are accepted."""
        assert _config(table_name=name).table_name == name

    @pytest.mark.parametrize("host", ["user:pw@host", "host/db", "host?x=1", "  "])
    def test_url_style_host_is_rejected(self, *, host: str) -> None:
        """A host that the driver would parse as a URL is rejected."""
        with pytest.raises(ValidationError) as exc_info:
            _config(host=host)
        assert any(error["loc"] == ("host",) for error in exc_info.value.errors())

    @pytest.mark.parametrize("port", [0, 65536])
    def test_port_range(self, *, port: int) -> None:
        """Ports outside 1-65535 are rejected."""
        with pytest.raises(ValidationError):
            _config(port=port)

    @pytest.mark.parametrize("ssl_mode", ["disable", "require", "verify_ca", "verify_identity"])
    def test_supported_ssl_modes(self, *, ssl_mode: str) -> None:
        """All documented TLS modes are accepted without a password."""
        assert _config(ssl_mode=ssl_mode).ssl_mode == ssl_mode

    def test_unsupported_ssl_mode_is_rejected(self) -> None:
        """Unknown TLS modes are rejected."""
        with pytest.raises(ValidationError):
            _config(ssl_mode="prefer")

    def test_upper_case_spellings_are_normalised(self) -> None:
        """Upper-case SQL spellings map to the lower-case values."""
        cfg = _config(distance_metric="EUCLIDEAN_DISTANCE", index_type="IVF_FLAT")
        assert cfg.distance_metric == "euclidean_distance"
        assert cfg.index_type == "ivf_flat"

    def test_unsupported_distance_metric_is_rejected(self) -> None:
        """Only dot_product and euclidean_distance are supported."""
        with pytest.raises(ValidationError):
            _config(distance_metric="cosine")

    def test_password_with_ssl_disabled_is_rejected(self) -> None:
        """Credentials must not be sent over an unencrypted connection."""
        with pytest.raises(ValidationError) as exc_info:
            _config(password="secret-value", ssl_mode="disable")  # pragma: allowlist secret
        assert PLAINTEXT_CREDENTIALS_ERROR in str(exc_info.value)

    def test_no_password_with_ssl_disabled_is_accepted(self) -> None:
        """An unauthenticated local connection may disable TLS."""
        assert _config(ssl_mode="disable").password is None

    def test_env_reference_is_accepted_when_set(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Both $VAR and ${VAR} references validate when the variable is set."""
        monkeypatch.setenv("TEST_S2_PASSWORD", "resolved")
        assert _config(password="$TEST_S2_PASSWORD").password == "$TEST_S2_PASSWORD"
        assert _config(password="${TEST_S2_PASSWORD}").password == "${TEST_S2_PASSWORD}"

    def test_unset_env_reference_is_rejected_without_naming_the_variable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The error names the password field, not the environment variable."""
        monkeypatch.delenv("TEST_S2_UNSET", raising=False)
        with pytest.raises(ValidationError) as exc_info:
            _config(password="${TEST_S2_UNSET}")
        message = "; ".join(format_pydantic_errors(exc=exc_info.value))
        assert "password references an environment variable that is not set" in message
        assert "TEST_S2_UNSET" not in message

    def test_vault_placeholder_is_accepted(self) -> None:
        """A vault:// reference passes validation; the executor resolves it before use."""
        config = _config(password="vault://secret/singlestore#password")  # pragma: allowlist secret
        assert config.password.startswith("vault://")

    def test_password_is_sensitive_in_json_schema(self) -> None:
        """Only the password is flagged sensitive."""
        properties = SingleStoreConfig.model_json_schema()["properties"]
        assert properties["password"].get("sensitive") is True
        assert properties["user"].get("sensitive") is not True

    def test_formatted_errors_do_not_leak_the_password(self) -> None:
        """Rendered validation errors never contain the supplied password."""
        with pytest.raises(ValidationError) as exc_info:
            _config(password="super-secret-value", ssl_mode="disable")  # pragma: allowlist secret
        assert "super-secret-value" not in "; ".join(format_pydantic_errors(exc=exc_info.value))
