# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Regression tests for BFF proxy authentication and ``/api/v1/*`` isolation."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from docpipe.api.auth.config import DEFAULT_COOKIE_NAME
from docpipe.api.auth.jwt_handler import JWTConfig, create_access_token
from docpipe.api.main import app

_JWT_SECRET = "bff-proxy-auth-test-secret-key-long-enough"  # pragma: allowlist secret


class _RecordingBffResponse:
    """Minimal httpx-like response returned by ``_RecordingBffClient``."""

    def __init__(self) -> None:
        self.status_code = 200
        self.content = b'{"proxied": true}'
        self.headers = {"content-type": "application/json"}


class _RecordingBffClient:
    """Fake ``httpx.AsyncClient`` that records every forwarded request."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def request(self, **kwargs: Any) -> _RecordingBffResponse:
        """Record the forwarded call and return a synthetic 200 JSON payload."""
        self.calls.append(kwargs)
        return _RecordingBffResponse()

    async def aclose(self) -> None:
        """No-op close hook."""


@pytest.fixture
def bff_client():
    """Attach a recording BFF client to ``app.state.bff_client`` for the test duration."""
    previous = getattr(app.state, "bff_client", None)
    recorder = _RecordingBffClient()
    app.state.bff_client = recorder
    try:
        yield recorder
    finally:
        app.state.bff_client = previous


@pytest.fixture
def jwt_config(monkeypatch, tmp_path) -> JWTConfig:
    """Configure a valid JWT secret in the environment and return its ``JWTConfig``."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JWT_SECRET_KEY", _JWT_SECRET)
    return JWTConfig(jwt_secret_key=_JWT_SECRET)


@pytest.fixture
def bearer_headers(jwt_config: JWTConfig) -> dict[str, str]:
    """Return an ``Authorization: Bearer`` header for an authenticated viewer."""
    token = create_access_token({"username": "oidc:generic:alice", "roles": ["viewer"]}, jwt_config)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def session_token(jwt_config: JWTConfig) -> str:
    """Return a signed session JWT suitable for cookie authentication."""
    return create_access_token({"username": "oidc:generic:alice", "roles": ["viewer"]}, jwt_config)


@pytest.mark.usefixtures("auth_enabled", "jwt_config")
class TestUnauthenticatedRequestsNeverReachBff:
    """When auth is enabled, no unauthenticated ``/api/*`` request may reach the BFF."""

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/v1/projects"),
            ("PUT", "/api/v1/projects"),
            ("DELETE", "/api/v1/projects"),
            ("PATCH", "/api/v1/projects"),
            ("GET", "/api/v1/does-not-exist"),
            ("POST", "/api/v1/does-not-exist"),
            ("GET", "/api/v1"),
            ("GET", "/api/projects"),
            ("POST", "/api/flows"),
            ("DELETE", "/api/flows"),
            ("GET", "/api/fetchOperatorMetadata"),
        ],
    )
    def test_unauthenticated_request_returns_401_and_skips_bff(
        self,
        *,
        bff_client: _RecordingBffClient,
        method: str,
        path: str,
    ) -> None:
        response = TestClient(app).request(method, path)

        assert response.status_code == 401
        assert response.headers.get("www-authenticate") == "Bearer"
        assert bff_client.calls == []


@pytest.mark.usefixtures("auth_enabled")
class TestAuthenticatedApiV1NeverForwardsToBff:
    """``/api/v1/*`` paths with wrong methods or unknown paths return 405/404, never BFF 200."""

    @pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH"])
    def test_unsupported_method_on_existing_v1_route_returns_405(
        self,
        *,
        bff_client: _RecordingBffClient,
        bearer_headers: dict[str, str],
        method: str,
    ) -> None:
        response = TestClient(app).request(method, "/api/v1/projects", headers=bearer_headers)

        assert response.status_code == 405
        allow_header = response.headers.get("allow", "")
        assert "GET" in allow_header
        assert "POST" in allow_header
        assert bff_client.calls == []

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/v1/does-not-exist"),
            ("POST", "/api/v1/does-not-exist"),
            ("GET", "/api/v1"),
            ("GET", "/api/v1/"),
            ("PUT", "/api//v1/projects"),
        ],
    )
    def test_unknown_v1_path_is_refused_without_forwarding_to_bff(
        self,
        *,
        bff_client: _RecordingBffClient,
        bearer_headers: dict[str, str],
        method: str,
        path: str,
    ) -> None:
        response = TestClient(app).request(method, path, headers=bearer_headers)

        assert response.status_code in {404, 405}
        assert bff_client.calls == []


class TestAuthDisabledApiV1StillNeverForwardsToBff:
    """Even with ``DOCPIPE_AUTH_ENABLED=false``, ``/api/v1/*`` must not leak into the BFF."""

    def test_unsupported_method_returns_405_when_auth_disabled(self, bff_client: _RecordingBffClient) -> None:
        response = TestClient(app).put("/api/v1/projects")

        assert response.status_code == 405
        assert bff_client.calls == []

    def test_unknown_v1_path_returns_404_when_auth_disabled(self, bff_client: _RecordingBffClient) -> None:
        response = TestClient(app).get("/api/v1/does-not-exist")

        assert response.status_code == 404
        assert bff_client.calls == []


@pytest.mark.usefixtures("auth_enabled")
class TestAuthenticatedBffProxyRequests:
    """Non-v1 ``/api/*`` routes forward to the BFF once session and CSRF checks pass."""

    def test_bearer_authenticated_request_forwards_to_bff(
        self,
        *,
        bff_client: _RecordingBffClient,
        bearer_headers: dict[str, str],
    ) -> None:
        response = TestClient(app).get("/api/projects?limit=10", headers=bearer_headers)

        assert response.status_code == 200
        assert response.json() == {"proxied": True}
        assert len(bff_client.calls) == 1
        assert bff_client.calls[0]["url"] == "/api/projects?limit=10"

    def test_cookie_authenticated_get_forwards_to_bff(
        self,
        *,
        bff_client: _RecordingBffClient,
        session_token: str,
    ) -> None:
        client = TestClient(app, cookies={DEFAULT_COOKIE_NAME: session_token})

        response = client.get("/api/fetchOperatorMetadata")

        assert response.status_code == 200
        assert len(bff_client.calls) == 1
        assert bff_client.calls[0]["url"] == "/api/fetchOperatorMetadata"

    @pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
    def test_cookie_authenticated_mutation_without_csrf_header_is_rejected(
        self,
        *,
        bff_client: _RecordingBffClient,
        session_token: str,
        method: str,
    ) -> None:
        client = TestClient(app, cookies={DEFAULT_COOKIE_NAME: session_token})

        response = client.request(method, "/api/flows", json={"name": "f"})

        assert response.status_code == 403
        assert bff_client.calls == []

    def test_cookie_authenticated_mutation_with_csrf_header_forwards_to_bff(
        self,
        *,
        bff_client: _RecordingBffClient,
        session_token: str,
    ) -> None:
        client = TestClient(app, cookies={DEFAULT_COOKIE_NAME: session_token})

        response = client.post(
            "/api/flows",
            json={"name": "f"},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )

        assert response.status_code == 200
        assert len(bff_client.calls) == 1
        assert bff_client.calls[0]["method"] == "POST"
        assert bff_client.calls[0]["url"] == "/api/flows"
