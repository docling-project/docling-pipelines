# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for security headers middleware.

Covers ``SecurityHeadersMiddleware`` (issue #41) with a dedicated test module.
The full application already asserts the basic headers and the docs/API CSP
split indirectly in ``tests/unit/api/test_app_startup.py``; these tests pin the
middleware in isolation, including CSP prefix matching, header overwriting,
handled-error responses, and preservation of the downstream response.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.responses import Response

from docpipe.api.middleware.security_headers import (
    API_CSP,
    DOCS_CSP,
    DOCS_PATH_PREFIXES,
    SecurityHeadersMiddleware,
)


def _make_app() -> FastAPI:
    """Build a minimal FastAPI app behind SecurityHeadersMiddleware."""
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/items")
    async def list_items():
        return {"items": []}

    @app.post("/items", status_code=201)
    async def create_item():
        return {"created": True}

    @app.get("/api/v1/docs")
    async def swagger_docs():
        return {"docs": "swagger"}

    @app.get("/api/v1/docs/oauth2-redirect")
    async def oauth2_redirect():
        return {"docs": "oauth2-redirect"}

    @app.get("/api/v1/redoc")
    async def redoc():
        return {"docs": "redoc"}

    @app.get("/api/v1/redoc/preview")
    async def redoc_preview():
        return {"docs": "redoc-preview"}

    @app.get("/api/v1/doc")
    async def singular_doc():
        return {"docs": "not-the-docs-ui"}

    @app.get("/api/docs")
    async def unversioned_docs():
        return {"docs": "not-the-docs-ui"}

    @app.get("/docs")
    async def root_docs():
        return {"docs": "not-the-docs-ui"}

    @app.get("/API/V1/DOCS")
    async def uppercase_docs():
        return {"docs": "not-the-docs-ui"}

    @app.get("/api/v1/openapi.json")
    async def openapi_json():
        return {"openapi": "3.1.0"}

    @app.get("/framed")
    async def framed():
        return JSONResponse(
            status_code=200,
            content={"framed": True},
            headers={"X-Frame-Options": "SAMEORIGIN", "X-Custom-Header": "kept"},
        )

    @app.get("/forbidden-thing")
    async def forbidden_thing():
        raise HTTPException(status_code=403, detail="not allowed here")

    return app


@pytest.fixture(scope="module")
def client() -> TestClient:
    """TestClient over a minimal app with SecurityHeadersMiddleware installed."""
    return TestClient(_make_app(), raise_server_exceptions=False)


def _assert_static_security_headers(response) -> None:
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"


class TestStaticSecurityHeaders:
    """The three static headers are present on every response."""

    @pytest.mark.parametrize("path", ["/items", "/api/v1/docs", "/api/v1/redoc", "/api/v1/openapi.json"])
    def test_headers_applied_to_api_and_docs_paths(self, client: TestClient, path: str):
        """X-Content-Type-Options, X-Frame-Options and Referrer-Policy are always set."""
        response = client.get(path)

        assert response.status_code == 200
        _assert_static_security_headers(response)

    @pytest.mark.parametrize("method", ["GET", "POST"])
    def test_headers_applied_regardless_of_method(self, client: TestClient, method: str):
        """Header injection is not limited to GET requests."""
        response = client.request(method, "/items")

        assert response.status_code in (200, 201)
        _assert_static_security_headers(response)

    def test_middleware_overwrites_downstream_header_values(self, client: TestClient):
        """A downstream X-Frame-Options is replaced with DENY; other headers are kept."""
        response = client.get("/framed")

        assert response.status_code == 200
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["x-custom-header"] == "kept"

    def test_response_body_status_and_content_type_are_preserved(self, client: TestClient):
        """Adding headers does not alter the downstream body or status."""
        response = client.get("/items")

        assert response.status_code == 200
        assert response.json() == {"items": []}
        assert "application/json" in response.headers["content-type"]


class TestContentSecurityPolicy:
    """CSP selection: relaxed for the docs UI prefixes, strict everywhere else."""

    @pytest.mark.parametrize(
        "path",
        [
            "/api/v1/docs",
            "/api/v1/docs/oauth2-redirect",
            "/api/v1/redoc",
            "/api/v1/redoc/preview",
        ],
    )
    def test_relaxed_csp_for_docs_paths_and_subpaths(self, client: TestClient, path: str):
        """Docs UI paths and their subpaths receive DOCS_CSP."""
        response = client.get(path)

        assert response.status_code == 200
        assert response.headers["content-security-policy"] == DOCS_CSP

    @pytest.mark.parametrize(
        "path",
        [
            "/items",
            "/api/v1/openapi.json",
            "/api/v1/doc",
            "/api/docs",
            "/docs",
            "/API/V1/DOCS",
        ],
    )
    def test_strict_csp_for_non_docs_paths(self, client: TestClient, path: str):
        """Non-docs paths - including look-alikes and other casings - receive API_CSP."""
        response = client.get(path)

        assert response.status_code == 200
        assert response.headers["content-security-policy"] == API_CSP

    def test_docs_path_with_query_string_gets_relaxed_csp(self, client: TestClient):
        """A query string does not change CSP selection for a docs path."""
        response = client.get("/api/v1/docs", params={"foo": "bar"})

        assert response.status_code == 200
        assert response.headers["content-security-policy"] == DOCS_CSP

    def test_strict_csp_directives(self, client: TestClient):
        """Strict CSP pins self-only defaults and forbids framing, without unsafe directives."""
        csp = client.get("/items").headers["content-security-policy"]

        assert "default-src 'self'" in csp
        assert "script-src 'self' https://cdn.jsdelivr.net" in csp
        assert "frame-ancestors 'none'" in csp
        assert "unsafe-inline" not in csp
        assert "unsafe-eval" not in csp

    def test_relaxed_csp_directives(self, client: TestClient):
        """Relaxed docs CSP allows inline/eval scripts yet still forbids framing."""
        csp = client.get("/api/v1/docs").headers["content-security-policy"]

        assert "default-src 'self'" in csp
        assert "'unsafe-inline'" in csp
        assert "'unsafe-eval'" in csp
        assert "frame-ancestors 'none'" in csp

    def test_docs_path_prefixes_constant(self):
        """The relaxed-CSP prefixes are exactly the Swagger and ReDoc paths."""
        assert DOCS_PATH_PREFIXES == ("/api/v1/docs", "/api/v1/redoc")


class TestErrorResponses:
    """Handled error responses still pass through the middleware."""

    def test_headers_on_handler_raised_http_exception(self, client: TestClient):
        """An HTTPException converted by FastAPI still gets all security headers."""
        response = client.get("/forbidden-thing")

        assert response.status_code == 403
        _assert_static_security_headers(response)
        assert response.headers["content-security-policy"] == API_CSP

    def test_headers_on_404_for_unknown_route(self, client: TestClient):
        """A routing 404 for an unknown path still gets all security headers."""
        response = client.get("/no-such-route")

        assert response.status_code == 404
        _assert_static_security_headers(response)
        assert response.headers["content-security-policy"] == API_CSP

    def test_headers_on_405_for_wrong_method(self, client: TestClient):
        """A 405 response still gets all security headers."""
        response = client.delete("/items")

        assert response.status_code == 405
        _assert_static_security_headers(response)


class TestDispatchDirectly:
    """Direct dispatch() tests pinning the prefix check without a full app."""

    @staticmethod
    def _request(*, path: str) -> SimpleNamespace:
        return SimpleNamespace(method="GET", url=SimpleNamespace(path=path))

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("path", "expected_csp"),
        [
            ("/api/v1/redoc", DOCS_CSP),
            ("/api/v1/docs", DOCS_CSP),
            ("/api/v1/flows", API_CSP),
            ("/health", API_CSP),
        ],
    )
    async def test_dispatch_selects_csp_by_path_prefix(self, path: str, expected_csp: str):
        """dispatch() applies DOCS_CSP only to docs prefixes and API_CSP elsewhere."""
        middleware = SecurityHeadersMiddleware(app=MagicMock())

        async def call_next(request):
            return Response(content="ok", status_code=200)

        response = await middleware.dispatch(self._request(path=path), call_next)

        assert response.headers["content-security-policy"] == expected_csp
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert response.status_code == 200
        assert response.body == b"ok"
