# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for PineconeClient connection management and secret redaction."""

import builtins
import sys
import types
from unittest.mock import MagicMock

import pytest

from docpipe.core.operators.vectordb.adapters.outbound.pinecone.client import (
    PineconeClient,
    redact_secrets,
    to_docpipe_exception,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException


class TestRedactSecrets:
    """Tests for Pinecone-local secret redaction."""

    def test_redacts_secrets_and_bearer_tokens(self) -> None:
        text = "Failed auth with key pcsk_secret_123 and Authorization: Bearer tok_xyz_999"
        redacted = redact_secrets(text=text, secrets=["pcsk_secret_123"])
        assert "pcsk_secret_123" not in redacted
        assert "tok_xyz_999" not in redacted
        assert "***" in redacted


class TestPineconeClient:
    """Tests for PineconeClient connection, index handle, and error handling."""

    def test_connect_resolves_env_var_and_returns_client(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TEST_PC_API_KEY", "pcsk_env_secret_value")
        mock_pc_instance = MagicMock()
        mock_pc_cls = MagicMock(return_value=mock_pc_instance)
        fake_pinecone = types.SimpleNamespace(Pinecone=mock_pc_cls)
        monkeypatch.setitem(sys.modules, "pinecone", fake_pinecone)

        client = PineconeClient(api_key="$TEST_PC_API_KEY", timeout=45)
        conn = client.connect()

        assert conn is mock_pc_instance
        mock_pc_cls.assert_called_once_with(api_key="pcsk_env_secret_value", timeout=45)  # pragma: allowlist secret
        assert client.resolved_secrets == ["pcsk_env_secret_value"]
        assert client.get_client() is mock_pc_instance
        client.close()
        assert client._client is None

    def test_get_index_uses_direct_host_when_configured(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc_instance = MagicMock()
        fake_pinecone = types.SimpleNamespace(Pinecone=MagicMock(return_value=mock_pc_instance))
        monkeypatch.setitem(sys.modules, "pinecone", fake_pinecone)

        client = PineconeClient(api_key="pcsk_direct", host="https://idx.svc.pinecone.io")  # pragma: allowlist secret
        client.get_index(index_name="my-idx")
        mock_pc_instance.Index.assert_called_once_with(host="https://idx.svc.pinecone.io")

    def test_get_index_uses_index_name_without_host(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc_instance = MagicMock()
        fake_pinecone = types.SimpleNamespace(Pinecone=MagicMock(return_value=mock_pc_instance))
        monkeypatch.setitem(sys.modules, "pinecone", fake_pinecone)

        client = PineconeClient(api_key="pcsk_direct")  # pragma: allowlist secret
        client.get_index(index_name="my-idx")
        mock_pc_instance.Index.assert_called_once_with(name="my-idx")

    def test_missing_pinecone_package_raises_docpipe_exception(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delitem(sys.modules, "pinecone", raising=False)
        real_import = builtins.__import__

        def _fake_import(name, *args, **kwargs):
            if name == "pinecone":
                raise ImportError("No module named 'pinecone'")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _fake_import)
        client = PineconeClient(api_key="pcsk_direct")  # pragma: allowlist secret
        with pytest.raises(DocpipeException, match="pinecone"):
            client.connect()

    def test_to_docpipe_exception_redacts_secrets_and_maps_timeout(self) -> None:
        exc = TimeoutError("timed out using key pcsk_secret_abc")
        dp_exc = to_docpipe_exception(exc=exc, operation="Upsert", secrets=["pcsk_secret_abc"])
        assert dp_exc.status_code == 503
        assert "pcsk_secret_abc" not in str(dp_exc)
        assert "***" in str(dp_exc)

    @staticmethod
    def _install_fake_pinecone(*, monkeypatch: pytest.MonkeyPatch, pinecone_cls: MagicMock) -> None:
        monkeypatch.setitem(sys.modules, "pinecone", types.SimpleNamespace(Pinecone=pinecone_cls))

    def test_connect_returns_cached_client_without_reinitializing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc_cls = MagicMock(return_value=MagicMock())
        self._install_fake_pinecone(monkeypatch=monkeypatch, pinecone_cls=mock_pc_cls)

        client = PineconeClient(api_key="pcsk_direct")  # pragma: allowlist secret
        first = client.connect()
        second = client.connect()

        assert first is second
        mock_pc_cls.assert_called_once()

    @pytest.mark.parametrize("api_key", ["", "   "])
    def test_connect_rejects_blank_api_key(self, monkeypatch: pytest.MonkeyPatch, api_key: str) -> None:
        self._install_fake_pinecone(monkeypatch=monkeypatch, pinecone_cls=MagicMock())

        client = PineconeClient(api_key=api_key)
        with pytest.raises(DocpipeException, match="api_key is required") as exc_info:
            client.connect()
        assert exc_info.value.status_code == 400

    def test_connect_unset_env_var_raises_configuration_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("TEST_PC_MISSING_KEY", raising=False)
        self._install_fake_pinecone(monkeypatch=monkeypatch, pinecone_cls=MagicMock())

        client = PineconeClient(api_key="$TEST_PC_MISSING_KEY")
        with pytest.raises(DocpipeException, match="TEST_PC_MISSING_KEY") as exc_info:
            client.connect()
        assert exc_info.value.status_code == 400

    def test_connect_wraps_sdk_init_failure_and_redacts_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc_cls = MagicMock(side_effect=RuntimeError("bad key pcsk_leaky_key"))
        self._install_fake_pinecone(monkeypatch=monkeypatch, pinecone_cls=mock_pc_cls)

        client = PineconeClient(api_key="pcsk_leaky_key")  # pragma: allowlist secret
        with pytest.raises(DocpipeException) as exc_info:
            client.connect()

        assert "pcsk_leaky_key" not in str(exc_info.value)
        assert exc_info.value.status_code == 500
        assert exc_info.value.__cause__ is None

    def test_connect_reraises_docpipe_exception_from_sdk(self, monkeypatch: pytest.MonkeyPatch) -> None:
        original = DocpipeException(message="boom", status_code=418)
        mock_pc_cls = MagicMock(side_effect=original)
        self._install_fake_pinecone(monkeypatch=monkeypatch, pinecone_cls=mock_pc_cls)

        client = PineconeClient(api_key="pcsk_direct")  # pragma: allowlist secret
        with pytest.raises(DocpipeException) as exc_info:
            client.connect()
        assert exc_info.value is original

    def test_get_index_wraps_sdk_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc_instance = MagicMock()
        mock_pc_instance.Index.side_effect = RuntimeError("no such index, key pcsk_idx_key")
        self._install_fake_pinecone(monkeypatch=monkeypatch, pinecone_cls=MagicMock(return_value=mock_pc_instance))

        client = PineconeClient(api_key="pcsk_idx_key")  # pragma: allowlist secret
        with pytest.raises(DocpipeException, match="my-idx") as exc_info:
            client.get_index(index_name="my-idx")
        assert "pcsk_idx_key" not in str(exc_info.value)

    def test_get_index_reraises_docpipe_exception(self, monkeypatch: pytest.MonkeyPatch) -> None:
        original = DocpipeException(message="boom", status_code=418)
        mock_pc_instance = MagicMock()
        mock_pc_instance.Index.side_effect = original
        self._install_fake_pinecone(monkeypatch=monkeypatch, pinecone_cls=MagicMock(return_value=mock_pc_instance))

        client = PineconeClient(api_key="pcsk_direct")  # pragma: allowlist secret
        with pytest.raises(DocpipeException) as exc_info:
            client.get_index(index_name="my-idx")
        assert exc_info.value is original

    def test_close_calls_sdk_close_and_is_idempotent(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc_instance = MagicMock()
        self._install_fake_pinecone(monkeypatch=monkeypatch, pinecone_cls=MagicMock(return_value=mock_pc_instance))

        client = PineconeClient(api_key="pcsk_direct")  # pragma: allowlist secret
        client.connect()
        client.close()
        client.close()

        mock_pc_instance.close.assert_called_once()
        assert client._client is None

    def test_close_suppresses_sdk_close_errors(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc_instance = MagicMock()
        mock_pc_instance.close.side_effect = RuntimeError("close failed")
        self._install_fake_pinecone(monkeypatch=monkeypatch, pinecone_cls=MagicMock(return_value=mock_pc_instance))

        client = PineconeClient(api_key="pcsk_direct")  # pragma: allowlist secret
        client.connect()
        client.close()

        assert client._client is None

    def test_redact_uses_resolved_secrets(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._install_fake_pinecone(monkeypatch=monkeypatch, pinecone_cls=MagicMock())

        client = PineconeClient(api_key="pcsk_redact_me")  # pragma: allowlist secret
        client.connect()
        assert "pcsk_redact_me" not in client._redact(text="error pcsk_redact_me happened")


class TestRedactSecretsEdgeCases:
    """Edge cases for redact_secrets."""

    def test_empty_text_returned_unchanged(self) -> None:
        assert redact_secrets(text="", secrets=["pcsk_x"]) == ""

    def test_empty_secret_is_ignored(self) -> None:
        assert redact_secrets(text="hello world", secrets=[""]) == "hello world"


class TestToDocpipeException:
    """Tests for exception conversion."""

    def test_docpipe_exception_returned_as_is(self) -> None:
        original = DocpipeException(message="boom", status_code=418)
        assert to_docpipe_exception(exc=original, operation="Op", secrets=[]) is original

    def test_status_attribute_included_in_message(self) -> None:
        class ApiError(Exception):
            status = 401

        dp_exc = to_docpipe_exception(exc=ApiError("unauthorized"), operation="Query", secrets=[])
        assert "status 401" in str(dp_exc)
        assert dp_exc.status_code == 500

    def test_unreachable_detected_from_class_name(self) -> None:
        class PineconeConnectionFailure(Exception):
            pass

        dp_exc = to_docpipe_exception(exc=PineconeConnectionFailure("x"), operation="Op", secrets=[])
        assert dp_exc.status_code == 503

    def test_unreachable_detected_from_cause_chain(self) -> None:
        try:
            try:
                raise ConnectionError("down")
            except ConnectionError as inner:
                raise RuntimeError("wrapper") from inner
        except RuntimeError as outer:
            dp_exc = to_docpipe_exception(exc=outer, operation="Op", secrets=[])
        assert dp_exc.status_code == 503

    def test_non_network_error_maps_to_500(self) -> None:
        dp_exc = to_docpipe_exception(exc=ValueError("bad value"), operation="Op", secrets=[])
        assert dp_exc.status_code == 500
