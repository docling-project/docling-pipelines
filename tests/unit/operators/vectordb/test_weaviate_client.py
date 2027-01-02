# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for WeaviateClient."""

import logging
import re
import traceback
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import grpc
import pytest
from weaviate.exceptions import WeaviateQueryError

from docpipe.core.operators.vectordb.adapters.outbound.weaviate.client import (
    WeaviateClient,
    redact_secrets,
    to_docpipe_exception,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException


class TestWeaviateClient:
    """Test suite for WeaviateClient connection, authentication, and error handling."""

    @pytest.mark.parametrize(
        ("secure", "environment"), [(False, {}), (True, {"trust_env": False}), (True, {"trust_env": True})]
    )
    @patch("weaviate.connect_to_custom")
    def test_custom_connection_none_auth(
        self, mock_connect: MagicMock, *, secure: bool, environment: dict[str, bool]
    ) -> None:
        """Verify custom connection with auth_type='none'."""
        mock_instance = MagicMock()
        mock_instance.is_ready.return_value = True
        mock_connect.return_value = mock_instance

        client = WeaviateClient(
            connection_type="custom",
            host="wv-host",
            port=8080,
            secure=secure,
            grpc_port=50051,
            auth_type="none",
            **environment,  # type: ignore[arg-type]
        )
        sdk_client = client.connect()

        assert sdk_client == mock_instance
        mock_connect.assert_called_once()
        kwargs = mock_connect.call_args.kwargs
        assert kwargs["http_host"] == "wv-host"
        assert kwargs["http_port"] == 8080
        assert kwargs["http_secure"] is secure
        assert kwargs["grpc_host"] == "wv-host"
        assert kwargs["grpc_port"] == 50051
        assert kwargs["grpc_secure"] is secure
        assert kwargs["auth_credentials"] is None
        assert kwargs["additional_config"].trust_env is environment.get("trust_env", False)
        assert kwargs["additional_config"].timeout.init == 30

    @pytest.mark.parametrize("trust_env", [False, True])
    @patch("weaviate.connect_to_weaviate_cloud")
    def test_cloud_connection_api_key(self, mock_connect: MagicMock, *, trust_env: bool) -> None:
        """Verify cloud connection with api_key auth."""
        mock_instance = MagicMock()
        mock_instance.is_ready.return_value = True
        mock_connect.return_value = mock_instance

        client = WeaviateClient(
            connection_type="cloud",
            cluster_url="https://test.weaviate.cloud",
            auth_type="api_key",
            api_key="my-api-key",  # pragma: allowlist secret
            trust_env=trust_env,
        )
        sdk_client = client.connect()

        assert sdk_client == mock_instance
        mock_connect.assert_called_once()
        kwargs = mock_connect.call_args.kwargs
        assert kwargs["cluster_url"] == "https://test.weaviate.cloud"
        assert kwargs["auth_credentials"] is not None
        assert kwargs["additional_config"].trust_env is trust_env
        assert kwargs["additional_config"].timeout.init == 30

    @patch("weaviate.connect_to_custom")
    def test_custom_connection_bearer_token(self, mock_connect: MagicMock) -> None:
        """Verify custom connection with bearer_token auth."""
        mock_instance = MagicMock()
        mock_instance.is_ready.return_value = True
        mock_connect.return_value = mock_instance

        client = WeaviateClient(
            connection_type="custom",
            host="wv-host",
            port=8080,
            secure=True,
            grpc_secure=True,
            auth_type="bearer_token",
            bearer_token="my-token",
        )
        client.connect()
        mock_connect.assert_called_once()
        assert mock_connect.call_args.kwargs["auth_credentials"] is not None

    @patch("weaviate.connect_to_custom")
    def test_custom_connection_client_password(self, mock_connect: MagicMock) -> None:
        """Verify custom connection with client_password auth."""
        mock_instance = MagicMock()
        mock_instance.is_ready.return_value = True
        mock_connect.return_value = mock_instance

        client = WeaviateClient(
            connection_type="custom",
            host="wv-host",
            port=8080,
            secure=True,
            grpc_secure=True,
            auth_type="client_password",
            username="admin",
            password="secret-password",  # pragma: allowlist secret
        )
        client.connect()
        mock_connect.assert_called_once()
        assert mock_connect.call_args.kwargs["auth_credentials"] is not None

    def test_plaintext_guard_custom_auth(self) -> None:
        """Verify plaintext guard rejects authenticated custom connections without calling connect."""
        client = WeaviateClient(
            connection_type="custom",
            host="localhost",
            port=8080,
            secure=False,
            auth_type="api_key",
            api_key="secret",  # pragma: allowlist secret
        )
        with patch("weaviate.connect_to_custom") as mock_connect:
            with pytest.raises(DocpipeException) as exc_info:
                client.connect()
            assert exc_info.value.status_code == 400
            assert "secure and grpc_secure must both be true" in str(exc_info.value)
            mock_connect.assert_not_called()

    @patch("weaviate.connect_to_custom")
    def test_env_var_resolution_in_client(
        self,
        mock_connect: MagicMock,
        *,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify environment variable expansion for credentials."""
        monkeypatch.setenv("TEST_WV_KEY", "actual-secret-key-123")
        mock_instance = MagicMock()
        mock_instance.is_ready.return_value = True
        mock_connect.return_value = mock_instance

        client = WeaviateClient(
            connection_type="custom",
            host="wv-host",
            secure=True,
            grpc_secure=True,
            auth_type="api_key",
            api_key="${TEST_WV_KEY}",
        )
        client.connect()
        mock_connect.assert_called_once()

    def test_unset_env_var_raises_exception(self, *, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify unset environment variable raises DocpipeException with 400 status."""
        monkeypatch.delenv("UNSET_KEY_XYZ", raising=False)
        client = WeaviateClient(
            connection_type="custom",
            host="wv-host",
            secure=True,
            grpc_secure=True,
            auth_type="api_key",
            api_key="${UNSET_KEY_XYZ}",
        )
        with pytest.raises(DocpipeException) as exc_info:
            client.connect()
        assert exc_info.value.status_code == 400
        assert "UNSET_KEY_XYZ is not set" in str(exc_info.value)

    @pytest.mark.parametrize("skip_init_checks", [False, True])
    @patch("weaviate.connect_to_custom")
    def test_not_ready_closes_client_and_raises_503(self, mock_connect: MagicMock, *, skip_init_checks: bool) -> None:
        """Verify client.is_ready() False closes SDK client and raises 503."""
        mock_instance = MagicMock()
        mock_instance.is_ready.return_value = False
        mock_connect.return_value = mock_instance

        client = WeaviateClient(
            connection_type="custom",
            host="localhost",
            port=8080,
            secure=False,
            auth_type="none",
            skip_init_checks=skip_init_checks,
        )
        with pytest.raises(DocpipeException) as exc_info:
            client.connect()

        assert exc_info.value.status_code == 503
        assert "is not ready" in str(exc_info.value)
        assert mock_connect.call_args.kwargs["skip_init_checks"] is skip_init_checks
        mock_instance.is_ready.assert_called_once()
        mock_instance.close.assert_called_once()
        assert client._client is None

    @patch("weaviate.connect_to_custom")
    def test_exception_after_connect_closes_client(self, mock_connect: MagicMock) -> None:
        """Verify an error during readiness check closes SDK client and raises 503."""
        mock_instance = MagicMock()
        mock_instance.is_ready.side_effect = RuntimeError("Readiness probe crashed")
        mock_connect.return_value = mock_instance

        client = WeaviateClient(
            connection_type="custom",
            host="localhost",
            port=8080,
            secure=False,
            auth_type="none",
        )
        with pytest.raises(DocpipeException) as exc_info:
            client.connect()

        assert exc_info.value.status_code == 503
        mock_instance.close.assert_called_once()
        assert client._client is None

    @patch("weaviate.connect_to_custom")
    def test_secret_redaction_in_exceptions_and_logs(
        self,
        mock_connect: MagicMock,
        *,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Verify configured secrets and Authorization headers are redacted in exceptions and logs."""
        secret = "super_confidential_key_999"  # pragma: allowlist secret
        mock_connect.side_effect = Exception(f"Connection failed: invalid auth for Bearer {secret} and token {secret}")

        client = WeaviateClient(
            connection_type="custom",
            host="localhost",
            port=8080,
            secure=True,
            grpc_secure=True,
            auth_type="api_key",
            api_key=secret,
        )

        with caplog.at_level(logging.INFO):
            with pytest.raises(DocpipeException) as exc_info:
                client.connect()

        err_msg = str(exc_info.value)
        assert secret not in err_msg
        assert "***" in err_msg

        # Also check caplog text
        assert secret not in caplog.text

    @patch("weaviate.connect_to_custom")
    def test_idempotent_close(self, mock_connect: MagicMock) -> None:
        """Verify close is idempotent and does not fail on multiple calls."""
        mock_instance = MagicMock()
        mock_instance.is_ready.return_value = True
        mock_connect.return_value = mock_instance

        client = WeaviateClient(
            connection_type="custom",
            host="localhost",
            port=8080,
            secure=False,
            auth_type="none",
        )
        client.connect()
        assert client._client is not None

        client.close()
        mock_instance.close.assert_called_once()
        assert client._client is None

        # Second close should be a no-op
        client.close()
        assert mock_instance.close.call_count == 1


class _FakeRpcError(grpc.RpcError):
    """gRPC error carrying a status code, as raised by the SDK's grpc stub."""

    def __init__(self, *, code: grpc.StatusCode, details: str = "") -> None:
        super().__init__(details)
        self._code = code
        self._details = details

    def code(self) -> grpc.StatusCode:
        return self._code

    def details(self) -> str:
        return self._details


def _sdk_wrapped_query_error(*, code: grpc.StatusCode, details: str = "boom") -> WeaviateQueryError:
    """Reproduce how weaviate's grpc_search wraps an RpcError: raised inside the except block."""
    try:
        try:
            raise _FakeRpcError(code=code, details=details)
        except grpc.RpcError as rpc:
            raise WeaviateQueryError(rpc.details(), "GRPC search")  # noqa: B904 - mirrors the SDK
    except WeaviateQueryError as wrapped:
        return wrapped


class TestConnectionTypeGuard:
    """The client enforces the connection type and TLS rule itself (flow enrichment skips WeaviateConfig)."""

    @pytest.mark.parametrize("connection_type", ["on-prem", "remote", "self-hosted"])
    def test_unsupported_connection_type_is_rejected_before_connecting(self, *, connection_type: str) -> None:
        with patch("weaviate.connect_to_custom") as custom, patch("weaviate.connect_to_weaviate_cloud") as cloud:
            client = WeaviateClient(connection_type=connection_type)
            with pytest.raises(DocpipeException, match="Unsupported connection_type") as exc_info:
                client.connect()
            assert exc_info.value.status_code == 400
            custom.assert_not_called()
            cloud.assert_not_called()


class TestUnreachableClassification:
    """to_docpipe_exception inspects the exception chain, not only the outer type."""

    @pytest.mark.parametrize("code", [grpc.StatusCode.DEADLINE_EXCEEDED, grpc.StatusCode.UNAVAILABLE])
    def test_wrapped_grpc_timeout_or_unavailable_is_503(self, code: grpc.StatusCode) -> None:
        exc = _sdk_wrapped_query_error(code=code)
        assert to_docpipe_exception(exc=exc, operation="op", secrets=[]).status_code == 503

    def test_wrapped_grpc_other_status_is_500(self) -> None:
        exc = _sdk_wrapped_query_error(code=grpc.StatusCode.INVALID_ARGUMENT)
        assert to_docpipe_exception(exc=exc, operation="op", secrets=[]).status_code == 500

    def test_plain_query_error_without_cause_is_500(self) -> None:
        assert (
            to_docpipe_exception(exc=WeaviateQueryError("x", "GRPC search"), operation="op", secrets=[]).status_code
            == 500
        )


class TestChainedExceptionsDoNotLeakSecrets:
    """Tracebacks and logged exceptions must not contain the credential even through the chain."""

    SECRET = "resolved-" + "credential-value"  # pragma: allowlist secret

    def test_formatted_traceback_has_no_secret(self) -> None:
        from docpipe.core.operators.vectordb.adapters.outbound.weaviate.index_manager import WeaviateIndexManager

        client = MagicMock()
        client.collections.exists.side_effect = RuntimeError(f"denied for {self.SECRET}")
        manager = WeaviateIndexManager(client=client, collection_name="TestDocs", secrets=[self.SECRET])
        with pytest.raises(DocpipeException) as exc_info:
            manager.collection_exists()
        rendered = "".join(traceback.format_exception(exc_info.value))
        assert self.SECRET not in rendered
        assert exc_info.value.__cause__ is None
        assert exc_info.value.__suppress_context__ is True

    def test_invalid_index_parameters_traceback_has_no_secret(self) -> None:
        """Pydantic echoes rejected input values, so the validation error must not stay on the chain."""
        from docpipe.core.operators.vectordb.adapters.outbound.weaviate.index_manager import WeaviateIndexManager

        client = MagicMock()
        client.collections.exists.return_value = False
        manager = WeaviateIndexManager(
            client=client,
            collection_name="TestDocs",
            index_type="hnsw",
            index_parameters={"ef_construction": self.SECRET},
            secrets=[self.SECRET],
        )
        with pytest.raises(DocpipeException, match="Invalid index_parameters") as exc_info:
            manager.create_collection(dimension_mapping={"embeddings": 8})
        assert exc_info.value.status_code == 400
        rendered = "".join(traceback.format_exception(exc_info.value))
        assert self.SECRET not in rendered
        assert exc_info.value.__cause__ is None

    def test_logger_exception_has_no_secret(self, caplog: pytest.LogCaptureFixture) -> None:
        from docpipe.core.operators.vectordb.adapters.outbound.weaviate.batch_processor import WeaviateBatchProcessor

        client = MagicMock()
        client.collections.get.side_effect = RuntimeError(f"denied for {self.SECRET}")
        processor = WeaviateBatchProcessor(client=client, collection_name="TestDocs", secrets=[self.SECRET])
        with caplog.at_level(logging.DEBUG):
            try:
                processor.get_document_count()
            except DocpipeException:
                logging.getLogger("test").exception("failed")
        assert self.SECRET not in caplog.text


class TestRedactionHelpers:
    """redact_secrets and to_docpipe_exception edge cases."""

    def test_redact_secrets_returns_empty_text_unchanged(self) -> None:
        """Empty text is returned as is."""
        assert redact_secrets(text="", secrets=["anything"]) == ""

    def test_redact_secrets_ignores_empty_secrets(self) -> None:
        """An empty entry in the secret list masks nothing; the other secrets are still masked."""
        assert redact_secrets(text="key abc used", secrets=["", "abc"]) == "key *** used"

    def test_to_docpipe_exception_returns_docpipe_exception_unchanged(self) -> None:
        """A DocpipeException is returned as the same object, keeping its status and message."""
        original = DocpipeException(message="already converted", status_code=400)

        assert to_docpipe_exception(exc=original, operation="op", secrets=[]) is original


class TestCredentialValidation:
    """Authenticated custom connections reject missing or unresolvable credentials before connecting."""

    @pytest.mark.parametrize(
        ("credentials", "message"),
        [
            ({"auth_type": "api_key"}, "api_key is required when auth_type is 'api_key'"),
            ({"auth_type": "bearer_token"}, "bearer_token is required when auth_type is 'bearer_token'"),
            (
                {"auth_type": "bearer_token", "bearer_token": "${UNSET_WV_BEARER}"},
                "Environment variable UNSET_WV_BEARER is not set",
            ),
            (
                {"auth_type": "client_password", "password": "pw"},  # pragma: allowlist secret
                "username and password are required when auth_type is 'client_password'",
            ),
            (
                {"auth_type": "client_password", "username": "user"},
                "username and password are required when auth_type is 'client_password'",
            ),
            (
                {"auth_type": "client_password", "username": "user", "password": "${UNSET_WV_PASSWORD}"},
                "Environment variable UNSET_WV_PASSWORD is not set",
            ),
            ({"auth_type": "oauth"}, "Unsupported auth_type: 'oauth'"),
        ],
    )
    def test_invalid_credentials_raise_400_without_connecting(
        self, *, monkeypatch: pytest.MonkeyPatch, credentials: dict[str, Any], message: str
    ) -> None:
        """Each missing, unresolvable or unsupported credential setting is a 400 and no connection is opened."""
        monkeypatch.delenv("UNSET_WV_BEARER", raising=False)
        monkeypatch.delenv("UNSET_WV_PASSWORD", raising=False)
        client = WeaviateClient(connection_type="custom", host="wv-host", secure=True, grpc_secure=True, **credentials)

        with patch("weaviate.connect_to_custom", autospec=True) as connect:
            with pytest.raises(DocpipeException, match=re.escape(message)) as exc_info:
                client.connect()

        assert exc_info.value.status_code == 400
        connect.assert_not_called()

    def test_cloud_without_cluster_url_raises_400_without_connecting(self) -> None:
        """A cloud connection without cluster_url is a 400 and the cloud SDK entry point is not called."""
        client = WeaviateClient(connection_type="cloud", auth_type="none")

        with patch("weaviate.connect_to_weaviate_cloud", autospec=True) as connect:
            with pytest.raises(DocpipeException, match=re.escape("cluster_url is required")) as exc_info:
                client.connect()

        assert exc_info.value.status_code == 400
        connect.assert_not_called()


class TestClientLifecycle:
    """connect/get_client reuse one SDK client; close() always forgets it."""

    @pytest.fixture
    def connect_to_custom(self) -> Iterator[MagicMock]:
        """Patch the custom-connection SDK entry point with a ready client."""
        with patch("weaviate.connect_to_custom", autospec=True) as connect:
            connect.return_value.is_ready.return_value = True
            yield connect

    def test_connect_twice_reuses_the_first_client(self, *, connect_to_custom: MagicMock) -> None:
        """A second connect() returns the existing client without opening another connection."""
        client = WeaviateClient(host="wv-host")

        first = client.connect()

        assert client.connect() is first
        connect_to_custom.assert_called_once()

    def test_get_client_connects_once(self, *, connect_to_custom: MagicMock) -> None:
        """get_client() connects on first use and returns the same client afterwards."""
        client = WeaviateClient(host="wv-host")

        first = client.get_client()

        assert first is connect_to_custom.return_value
        assert client.get_client() is first
        connect_to_custom.assert_called_once()

    def test_close_error_is_logged_redacted_and_client_is_released(
        self, *, connect_to_custom: MagicMock, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A failing SDK close is logged with the credential masked, and the next get_client() reconnects."""
        secret = "close-time-" + "credential"  # pragma: allowlist secret
        monkeypatch.setattr(logging.getLogger("docpipe"), "propagate", True)
        connect_to_custom.return_value.close.side_effect = RuntimeError(f"close failed for {secret}")
        client = WeaviateClient(host="wv-host", secure=True, grpc_secure=True, auth_type="api_key", api_key=secret)
        client.connect()

        with caplog.at_level(logging.WARNING):
            client.close()

        assert "Error closing Weaviate client" in caplog.text
        assert secret not in caplog.text
        client.get_client()
        assert connect_to_custom.call_count == 2
