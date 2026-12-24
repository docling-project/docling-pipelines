# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for MilvusClient parameter validation, per-auth_type connection arguments, and close()."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from docpipe.core.operators.vectordb.adapters.outbound.milvus.client import (
    MILVUS_LITE_GRPC_OPTIONS,
    MilvusClient,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode

PYMILVUS_PATH = "docpipe.core.operators.vectordb.adapters.outbound.milvus.client.PyMilvusClient"
SECRET = "s3cr3t-value"  # pragma: allowlist secret


@pytest.fixture
def pymilvus_cls() -> Iterator[MagicMock]:
    """Patch the pymilvus client class with an autospec mock whose instances list no collections."""
    with patch(PYMILVUS_PATH, autospec=True) as cls:
        cls.return_value.list_collections.return_value = []
        yield cls


class TestParameterValidation:
    """connect() rejects incomplete configurations with a 400 before any client is created."""

    @pytest.mark.parametrize(
        ("config", "message"),
        [
            ({}, "'auth_type' is required"),
            ({"auth_type": "kerberos"}, "Invalid auth_type 'kerberos'"),
            ({"auth_type": "lite"}, "'uri' is required for lite auth_type"),
            ({"auth_type": "uri"}, "'uri' is required for uri auth_type"),
            ({"auth_type": "token", "host": "h", "token": SECRET}, "'username' is required for token auth_type"),
            ({"auth_type": "token", "host": "h", "username": "u"}, "'token' is required for token auth_type"),
            (
                {"auth_type": "grpc", "host": "h", "password": SECRET},
                "'username' and 'password' are required for grpc auth_type",
            ),
            (
                {"auth_type": "grpc", "host": "h", "username": "u"},
                "'username' and 'password' are required for grpc auth_type",
            ),
        ],
    )
    def test_incomplete_configuration_is_rejected_before_connecting(
        self, *, pymilvus_cls: MagicMock, config: dict[str, Any], message: str
    ) -> None:
        """Each missing or invalid parameter raises a 400 naming it, and no pymilvus client is built."""
        client = MilvusClient(**config)

        with pytest.raises(DocpipeException, match=re.escape(message)) as exc_info:
            client.connect()

        assert exc_info.value.status_code == 400
        assert exc_info.value.error_code == ErrorCode.OPERATOR_CONFIGURATION_INVALID
        pymilvus_cls.assert_not_called()


class TestConnectionArguments:
    """connect() builds the pymilvus client with the URI and token each auth_type requires."""

    def test_token_auth_builds_https_uri_and_ibmlhtoken(self, *, pymilvus_cls: MagicMock) -> None:
        """token auth connects to https://host:port with the token prefixed by ibmlhtoken_<username>."""
        client = MilvusClient(auth_type="token", host="wxd.example", port=443, username="alice", token=SECRET)

        assert client.connect() is pymilvus_cls.return_value

        pymilvus_cls.assert_called_once_with(
            db_name="default",
            timeout=60,
            uri="https://wxd.example:443",
            secure=False,
            token=f"ibmlhtoken_alice:{SECRET}",
        )

    @pytest.mark.parametrize("host", ["wxd.example", "https://wxd.example"])
    def test_grpc_auth_builds_single_https_prefix_and_credentials_token(
        self, *, pymilvus_cls: MagicMock, host: str
    ) -> None:
        """grpc auth adds https:// only when the host lacks it and passes username:password as token."""
        client = MilvusClient(
            auth_type="grpc", host=host, port=31000, username="ibmlhapikey_bob", password=SECRET, secure=True
        )

        client.connect()

        pymilvus_cls.assert_called_once_with(
            db_name="default",
            timeout=60,
            uri="https://wxd.example:31000",
            secure=True,
            token=f"ibmlhapikey_bob:{SECRET}",
        )

    def test_standalone_auth_with_credentials_sends_them_as_token(self, *, pymilvus_cls: MagicMock) -> None:
        """standalone auth connects over http://host:port and passes username:password as token."""
        client = MilvusClient(auth_type="standalone", host="localhost", username="root", password=SECRET)

        client.connect()

        pymilvus_cls.assert_called_once_with(
            db_name="default", timeout=60, uri="http://localhost:19530", token=f"root:{SECRET}"
        )

    def test_lite_auth_creates_parent_directory_and_opens_db_file(
        self, *, pymilvus_cls: MagicMock, tmp_path: Path
    ) -> None:
        """lite auth creates the missing parent directory and opens the .db path without db_name or timeout."""
        db_file = tmp_path / "nested" / "milvus.db"
        client = MilvusClient(auth_type="lite", uri=str(db_file))

        assert client.connect() is pymilvus_cls.return_value

        assert db_file.parent.is_dir()
        pymilvus_cls.assert_called_once_with(str(db_file), grpc_options=MILVUS_LITE_GRPC_OPTIONS)


class TestGetClientAndClose:
    """get_client() connects lazily; close() is a no-op without a connection."""

    def test_close_without_connection_does_nothing(self, *, pymilvus_cls: MagicMock) -> None:
        """close() on a never-connected client neither creates nor closes a pymilvus client."""
        client = MilvusClient(auth_type="standalone", host="localhost")

        client.close()

        pymilvus_cls.assert_not_called()

    def test_get_client_after_close_reconnects(self, *, pymilvus_cls: MagicMock) -> None:
        """After close() the next get_client() builds a new pymilvus client."""
        client = MilvusClient(auth_type="standalone", host="localhost")
        client.get_client()
        client.close()

        client.get_client()

        assert pymilvus_cls.call_count == 2
        pymilvus_cls.return_value.close.assert_called_once_with()
