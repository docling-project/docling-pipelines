# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Regression tests for BFF proxy authentication and ``/api/v1/*`` isolation."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jwt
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
def bff_client() -> Iterator[_RecordingBffClient]:
    """Attach a recording BFF client to ``app.state.bff_client`` for the test duration."""
    previous = getattr(app.state, "bff_client", None)
    recorder = _RecordingBffClient()
    app.state.bff_client = recorder
    try:
        yield recorder
    finally:
        app.state.bff_client = previous


@pytest.fixture
def jwt_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> JWTConfig:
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

    def test_invalid_bearer_token_on_non_v1_path_returns_401_and_skips_bff(
        self,
        bff_client: _RecordingBffClient,
    ) -> None:
        response = TestClient(app).get("/api/projects", headers={"Authorization": "Bearer not-a-valid-jwt"})

        assert response.status_code == 401
        assert response.headers.get("www-authenticate") == "Bearer"
        assert bff_client.calls == []

    def test_expired_bearer_token_on_non_v1_path_returns_401_and_skips_bff(
        self,
        *,
        bff_client: _RecordingBffClient,
        jwt_config: JWTConfig,
    ) -> None:
        expired = jwt.encode(
            {"username": "oidc:generic:alice", "exp": datetime.now(UTC) - timedelta(minutes=5)},
            jwt_config.jwt_secret_key,
            algorithm=jwt_config.jwt_algorithm,
        )

        response = TestClient(app).get("/api/projects", headers={"Authorization": f"Bearer {expired}"})

        assert response.status_code == 401
        assert response.headers.get("www-authenticate") == "Bearer"
        assert bff_client.calls == []

    @pytest.mark.parametrize(
        ("method", "path", "expected_status"),
        [
            ("HEAD", "/api/projects", 405),
            ("OPTIONS", "/api/projects", 405),
            ("HEAD", "/api/v1/projects", 405),
            ("OPTIONS", "/api/v1/projects", 405),
        ],
    )
    def test_head_and_options_without_cors_preflight_never_reach_bff(
        self,
        *,
        bff_client: _RecordingBffClient,
        method: str,
        path: str,
        expected_status: int,
    ) -> None:
        response = TestClient(app).request(method, path)

        assert response.status_code == expected_status
        assert bff_client.calls == []


@pytest.mark.usefixtures("auth_enabled")
class TestAuthenticatedApiV1NeverForwardsToBff:
    """``/api/v1/*`` paths with wrong methods or unknown paths return 405/404, never BFF 200."""

    @pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH"])
    def test_unsupported_method_on_existing_v1_route_returns_405_with_exact_allow(
        self,
        *,
        bff_client: _RecordingBffClient,
        bearer_headers: dict[str, str],
        method: str,
    ) -> None:
        response = TestClient(app).request(method, "/api/v1/projects", headers=bearer_headers)

        assert response.status_code == 405
        assert response.headers.get("allow") == "GET, POST"
        assert bff_client.calls == []

    def test_unsupported_method_under_non_empty_root_path_still_returns_405(
        self,
        *,
        bff_client: _RecordingBffClient,
        bearer_headers: dict[str, str],
    ) -> None:
        client = TestClient(app, root_path="/subpath")

        response = client.put("/subpath/api/v1/projects", headers=bearer_headers)

        assert response.status_code == 405
        assert response.headers.get("allow") == "GET, POST"
        assert bff_client.calls == []

    @pytest.mark.parametrize(
        ("method", "path", "expected_status"),
        [
            ("GET", "/api/v1/does-not-exist", 404),
            ("POST", "/api/v1/does-not-exist", 404),
            ("GET", "/api/v1", 404),
            ("GET", "/api/v1/", 404),
            ("PUT", "/api//v1/projects", 404),
            ("PUT", "/api/%761/projects", 405),
            ("PUT", "/api/%25761/projects", 405),
            ("GET", "/api/%25761/does-not-exist", 404),
        ],
    )
    def test_unknown_or_encoded_v1_path_is_refused_without_forwarding_to_bff(
        self,
        *,
        bff_client: _RecordingBffClient,
        bearer_headers: dict[str, str],
        method: str,
        path: str,
        expected_status: int,
    ) -> None:
        response = TestClient(app).request(method, path, headers=bearer_headers)

        assert response.status_code == expected_status
        assert bff_client.calls == []

    @pytest.mark.parametrize(
        "raw_path",
        [
            "/api/a/%2e%2e/v1/projects",
            "/api/a/%252e%252e/v1/projects",
            "/api/%2e/projects",
            "/api/flows%5c..%5cv1",
        ],
    )
    def test_dot_segment_and_backslash_paths_return_400_and_skip_bff(
        self,
        *,
        bff_client: _RecordingBffClient,
        bearer_headers: dict[str, str],
        raw_path: str,
    ) -> None:
        response = TestClient(app).get(raw_path, headers=bearer_headers)

        assert response.status_code == 400
        assert bff_client.calls == []


class TestAuthDisabledApiV1StillNeverForwardsToBff:
    """Even with ``DOCPIPE_AUTH_ENABLED=false``, ``/api/v1/*`` must not leak into the BFF."""

    def test_unsupported_method_returns_405_when_auth_disabled(self, bff_client: _RecordingBffClient) -> None:
        response = TestClient(app).put("/api/v1/projects")

        assert response.status_code == 405
        assert response.headers.get("allow") == "GET, POST"
        assert bff_client.calls == []

    def test_unknown_v1_path_returns_404_when_auth_disabled(self, bff_client: _RecordingBffClient) -> None:
        response = TestClient(app).get("/api/v1/does-not-exist")

        assert response.status_code == 404
        assert bff_client.calls == []


@pytest.mark.usefixtures("auth_enabled")
class TestAuthenticatedBffProxyRequests:
    """Non-v1 ``/api/*`` routes forward to the BFF once session and CSRF checks pass."""

    def test_authenticated_non_v1_request_returns_404_when_bff_client_is_none(
        self,
        bearer_headers: dict[str, str],
    ) -> None:
        previous = getattr(app.state, "bff_client", None)
        app.state.bff_client = None
        try:
            response = TestClient(app).get("/api/projects", headers=bearer_headers)
        finally:
            app.state.bff_client = previous

        assert response.status_code == 404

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
