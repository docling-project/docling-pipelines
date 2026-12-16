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
