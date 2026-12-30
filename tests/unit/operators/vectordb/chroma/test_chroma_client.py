# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the Chroma client wrapper."""

import json
from typing import Any

import httpx
import pytest

from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import ChromaConfig
from docpipe.exceptions.docpipe_exceptions import DocpipeException

from .fakes import (
    ChromaAuthError,
    FakeServer,
    FakeSharedSystemClient,
    InternalError,
    InvalidArgumentError,
    NotFoundError,
    RateLimitError,
)


def _open(**values: Any) -> Any:
    from docpipe.core.operators.vectordb.adapters.outbound.chroma.client import ChromaConnection, ConnectionSettings

    config = ChromaConfig.model_validate({"collection_name": "docs", **values})
    return ChromaConnection.open(settings=ConnectionSettings.from_config(config), max_connections=7)


def _http_error(status: int) -> Exception:
    """Return what the SDK raises for a response without a known error body."""
    request = httpx.Request("POST", "http://x")
    error = Exception("body")
    error.__context__ = httpx.HTTPStatusError("x", request=request, response=httpx.Response(status, request=request))
    return error


def _wrapped(cause: Exception) -> Exception:
    error = ValueError("Could not connect to a Chroma server")
    error.__context__ = cause
    return error


def test_server_connection(server: FakeServer) -> None:
    sdk = _open(host="::1", port=9000, api_key="unused").sdk
    assert (sdk.tenant, sdk.database) == ("default_tenant", "default_database")
    settings = sdk.settings
    assert settings.chroma_server_host == "http://[::1]:9000"
    assert settings.chroma_server_headers == {}  # the key is not sent when authentication is off
    assert settings.anonymized_telemetry is False
    assert settings.chroma_overwrite_singleton_tenant_database_access_from_auth is False
    assert settings.chroma_http_max_connections == 7


@pytest.mark.parametrize(
    ("header", "expected"),
    [("authorization", {"Authorization": "Bearer s3cret"}), ("x-chroma-token", {"X-Chroma-Token": "s3cret"})],
)
def test_token_header(server: FakeServer, header: str, expected: dict[str, str]) -> None:
    sdk = _open(auth_type="token", api_key="s3cret", auth_header=header).sdk
    assert sdk.settings.chroma_server_headers == expected


def test_cloud_connection(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHROMA_TEST_KEY", "s3cret")
    monkeypatch.setenv("CHROMA_TENANT", "other")
    sdk = _open(connection_type="cloud", api_key="${CHROMA_TEST_KEY}", host="ignored").sdk
    assert (sdk.tenant, sdk.database) == (None, None)
    assert sdk.settings.chroma_server_host == "https://api.trychroma.com:443"
    assert sdk.settings.chroma_server_headers == {"X-Chroma-Token": "s3cret"}
    assert sdk.settings.chroma_overwrite_singleton_tenant_database_access_from_auth is True


def test_every_request_is_bounded(server: FakeServer) -> None:
    sdk = _open(timeout=5).sdk
    assert 0 < sdk.identity_timeout.read <= 5
    assert 0 < sdk.admin_timeout.read <= sdk.identity_timeout.read
    assert [session.timeout for session in sdk.http_sessions] == [httpx.Timeout(5)] * 2


def test_close_releases_everything(server: FakeServer) -> None:
    connection, other = _open(), _open()
    connection.close()
    connection.close()
    assert connection.sdk.closed
    assert all(session.closed for session in connection.sdk.http_sessions)
    assert set(FakeSharedSystemClient._identifier_to_system.values()) == {
        other.sdk._system,
        other.sdk._admin_client._system,
    }


def test_close_does_not_raise(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    connection = _open()

    def fail() -> None:
        raise RuntimeError("already gone")

    monkeypatch.setattr(connection.sdk, "close", fail)
    connection.close()
    assert all(session.closed for session in connection.sdk.http_sessions)


@pytest.mark.parametrize("step", ["on_connect", "on_validate"])
def test_failed_connection_closes_its_sessions(server: FakeServer, step: str) -> None:
    def refuse() -> None:
        raise _wrapped(httpx.ConnectError("refused"))

    setattr(server, step, refuse)
    with pytest.raises(DocpipeException, match="Chroma at localhost:8000") as error:
        _open()
    assert error.value.status_code == 503
    (sdk,) = server.clients
    assert len(sdk.http_sessions) == (1 if step == "on_connect" else 2)
    assert all(session.closed for session in sdk.http_sessions)
    assert FakeSharedSystemClient._identifier_to_system == {}


@pytest.mark.parametrize("mask_host", [True, False])
def test_errors_name_the_host_unless_it_is_a_secret(server: FakeServer, mask_host: bool) -> None:
    def refuse() -> None:
        raise httpx.ConnectError("no route to chroma.internal")

    server.on_connect = refuse
    with pytest.raises(DocpipeException) as error:
        _open(host="chroma.internal", mask_host=mask_host)
    assert ("chroma.internal" in str(error.value)) is not mask_host
    assert ":8000" in str(error.value)
    assert error.value.status_code == 503


def test_errors_do_not_carry_the_key(server: FakeServer) -> None:
    def refuse() -> None:
        raise ChromaAuthError('denied: a"b, header Bearer other-token, body ' + json.dumps('a"b') + "x" * 1000)

    server.on_connect = refuse
    with pytest.raises(DocpipeException) as error:
        _open(auth_type="token", api_key='a"b')
    message = str(error.value)
    assert 'a"b' not in message
    assert 'a\\"b' not in message
    assert "other-token" not in message
    assert len(message) < 700
    assert error.value.__cause__ is None
    assert error.value.status_code == 500


@pytest.mark.parametrize(
    "echoed", ["czNjcmV0L2sra2V5PQ==", "czNjcmV0L2sra2V5PQ", "s3cret%2Fk%2Bkey%3D", "s3cret/k%2Bkey%3D"]
)
def test_errors_do_not_carry_an_encoded_key(server: FakeServer, echoed: str) -> None:
    def refuse() -> None:
        raise ChromaAuthError(f"denied: <{echoed}>")

    server.on_connect = refuse
    with pytest.raises(DocpipeException, match=r"denied: <\*\*\*>"):
        _open(auth_type="token", api_key="s3cret/k+key=")  # pragma: allowlist secret


def test_unsupported_client_is_refused(server: FakeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    from .fakes import FakeClient

    def renamed(self: Any) -> None:
        """Stand for a release that no longer calls the method the timeout depends on."""

    from docpipe.core.operators.vectordb.adapters.outbound.chroma import client

    monkeypatch.setattr(client._BoundedClient, "get_user_identity", renamed)
    with pytest.raises(DocpipeException, match="timeout cannot be set"):
        _open()
    assert isinstance(server.clients[0], FakeClient)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (httpx.ReadTimeout("slow"), "temporary"),
        (_wrapped(httpx.ConnectError("refused")), "temporary"),
        (RateLimitError("slow down"), "temporary"),
        (_http_error(503), "temporary"),
        (InvalidArgumentError("bad"), "rejected"),
        (_http_error(413), "rejected"),
        (ValueError("Expected IDs to be unique"), "rejected"),
        (ChromaAuthError("no"), "persistent"),
        (NotFoundError("gone"), "persistent"),
        (InternalError("oops"), "other"),
        (_http_error(500), "other"),
        (_http_error(302), "other"),
        (json.JSONDecodeError("not JSON", "<html>", 0), "other"),
        (RuntimeError("?"), "other"),
    ],
)
def test_failure_classification(server: FakeServer, error: Exception, expected: str) -> None:
    from docpipe.core.operators.vectordb.adapters.outbound.chroma.client import classify_failure

    assert classify_failure(error) == expected
