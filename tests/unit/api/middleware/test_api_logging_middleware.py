# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for API logging middleware.

Covers ``ApiLoggingMiddleware`` (issue #41), which previously had no dedicated
unit tests: request/response logging with duration, filtering of the exact
health-check paths ``/health`` and ``/``, and behaviour when the downstream
handler raises. Tests use a real FastAPI app through ``TestClient`` where the
full middleware stack matters, and direct ``dispatch()`` calls where a
deterministic clock or failing downstream is needed.
"""

import logging
import re
from collections.abc import Generator
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse, Response

import docpipe.api.middleware.api_logging_middleware as api_logging_module
from docpipe.api.middleware.api_logging_middleware import ApiLoggingMiddleware

LOGGER_NAME = "docpipe.api.middleware.api_logging_middleware"
DURATION_RE = re.compile(r"\[Duration: (\d+\.\d+)ms\]")


def _make_app() -> FastAPI:
    """Build a minimal FastAPI app behind ApiLoggingMiddleware."""
    app = FastAPI()
    app.add_middleware(ApiLoggingMiddleware)

    @app.get("/")
    async def root():
        return {"message": "root"}

    @app.get("/health")
    async def health():
        return {"status": "healthy"}

    @app.get("/healthz")
    async def healthz():
        return {"status": "healthy"}

    @app.get("/items")
    async def list_items():
        return {"items": []}

    @app.post("/items", status_code=201)
    async def create_item():
        return {"created": True}

    @app.put("/items/{item_id}")
    async def replace_item(item_id: str):
        return {"id": item_id}

    @app.delete("/items/{item_id}")
    async def delete_item(item_id: str):
        return {"deleted": item_id}

    @app.get("/missing-thing")
    async def missing_thing():
        raise HTTPException(status_code=404, detail="thing not found")

    return app


@pytest.fixture(scope="module")
def client() -> TestClient:
    """TestClient over a minimal app with ApiLoggingMiddleware installed."""
    return TestClient(_make_app(), raise_server_exceptions=False)


@pytest.fixture
def info_logs(caplog: pytest.LogCaptureFixture) -> Generator[pytest.LogCaptureFixture, None, None]:
    """Capture INFO records emitted by the logging middleware.

    The caplog handler is attached directly to the middleware logger with
    propagation paused, so capture works whether or not application logging
    setup (which may disable propagation) has already run in this process.
    The ``caplog`` fixture itself is yielded (not ``caplog.records``) because
    pytest rebinds the handler's record list between test phases; reading
    ``caplog.records`` inside each test always sees the current list.
    """
    module_logger = logging.getLogger(LOGGER_NAME)
    was_propagating = module_logger.propagate
    module_logger.propagate = False
    module_logger.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    try:
        yield caplog
    finally:
        module_logger.removeHandler(caplog.handler)
        module_logger.propagate = was_propagating


def _messages(records: list[logging.LogRecord]) -> list[str]:
    return [record.getMessage() for record in records]


class TestRequestResponseLogging:
    """Non-health requests log a request line and a timed response line."""

    def test_get_logs_request_method_and_path(self, client: TestClient, info_logs: pytest.LogCaptureFixture):
        """A GET to a normal route logs 'Request: GET /items' at INFO level."""
        response = client.get("/items")

        assert response.status_code == 200
        messages = _messages(info_logs.records)
        assert "Request: GET /items" in messages
        assert all(record.levelname == "INFO" for record in info_logs.records)
        assert all(record.name == LOGGER_NAME for record in info_logs.records)

    def test_get_logs_response_status_and_duration(self, client: TestClient, info_logs: pytest.LogCaptureFixture):
        """The response line carries the status code and a non-negative duration."""
        response = client.get("/items")

        assert response.status_code == 200
        response_lines = [m for m in _messages(info_logs.records) if m.startswith("Response:")]
        assert len(response_lines) == 1
        assert response_lines[0].startswith("Response: 200 GET /items ")
        match = DURATION_RE.search(response_lines[0])
        assert match is not None
        assert float(match.group(1)) >= 0

    def test_post_logs_created_status(self, client: TestClient, info_logs: pytest.LogCaptureFixture):
        """A POST answered with 201 logs the 201 status, not a hard-coded 200."""
        response = client.post("/items")

        assert response.status_code == 201
        assert "Request: POST /items" in _messages(info_logs.records)
        assert any(m.startswith("Response: 201 POST /items ") for m in _messages(info_logs.records))

    @pytest.mark.parametrize(
        ("method", "path"),
        [("PUT", "/items/42"), ("DELETE", "/items/42")],
    )
    def test_write_methods_are_logged_with_method(
        self, client: TestClient, info_logs: pytest.LogCaptureFixture, method: str, path: str
    ):
        """PUT and DELETE are logged with their own method and concrete path."""
        response = client.request(method, path)

        assert response.status_code == 200
        assert f"Request: {method} {path}" in _messages(info_logs.records)
        assert any(m.startswith(f"Response: 200 {method} {path} ") for m in _messages(info_logs.records))

    def test_query_string_is_not_logged(self, client: TestClient, info_logs: pytest.LogCaptureFixture):
        """Only the path is logged: the query string never reaches the log line."""
        response = client.get("/items", params={"q": "secret-search", "page": "2"})

        assert response.status_code == 200
        joined = "\n".join(_messages(info_logs.records))
        assert "Request: GET /items" in joined
        assert "secret-search" not in joined
        assert "page" not in joined

    def test_error_status_is_logged(self, client: TestClient, info_logs: pytest.LogCaptureFixture):
        """A handler-raised HTTPException is logged with its error status code."""
        response = client.get("/missing-thing")

        assert response.status_code == 404
        assert "Request: GET /missing-thing" in _messages(info_logs.records)
        assert any(m.startswith("Response: 404 GET /missing-thing ") for m in _messages(info_logs.records))

    def test_response_body_and_headers_are_preserved(self, client: TestClient):
        """Logging must not alter the response body, status, or content type."""
        response = client.get("/items")

        assert response.status_code == 200
        assert response.json() == {"items": []}
        assert "application/json" in response.headers["content-type"]


class TestHealthCheckFiltering:
    """Only the exact paths in HEALTH_CHECK_PATHS skip logging."""

    @pytest.mark.parametrize("path", ["/", "/health"])
    def test_health_paths_are_not_logged(self, client: TestClient, info_logs: pytest.LogCaptureFixture, path: str):
        """Requests to '/' and '/health' reach the handler without any log lines."""
        response = client.get(path)

        assert response.status_code == 200
        assert info_logs.records == []

    @pytest.mark.parametrize("path", ["/healthz", "/items"])
    def test_near_health_paths_are_logged(self, client: TestClient, info_logs: pytest.LogCaptureFixture, path: str):
        """Look-alike paths such as '/healthz' are not health checks and are logged."""
        response = client.get(path)

        assert response.status_code == 200
        assert f"Request: GET {path}" in _messages(info_logs.records)

    def test_health_check_paths_constant(self):
        """The filtered set is exactly {'/health', '/'} - no more, no fewer."""
        assert ApiLoggingMiddleware.HEALTH_CHECK_PATHS == {"/health", "/"}


class TestDispatchTimingAndErrors:
    """Direct dispatch() tests for duration maths and downstream failures."""

    @staticmethod
    def _request(*, method: str, path: str) -> SimpleNamespace:
        return SimpleNamespace(method=method, url=SimpleNamespace(path=path))

    @pytest.mark.anyio
    async def test_duration_is_elapsed_wall_time_in_milliseconds(self, info_logs: pytest.LogCaptureFixture):
        """Duration is (end - start) * 1000, formatted to two decimal places."""
        middleware = ApiLoggingMiddleware(app=MagicMock())

        async def call_next(request):
            return Response(content="ok", status_code=200)

        readings = iter([100.0, 100.25])
        fake_time_module = SimpleNamespace(time=lambda: next(readings, 100.25))
        with patch.object(api_logging_module, "time", fake_time_module):
            response = await middleware.dispatch(self._request(method="GET", path="/items"), call_next)

        assert response.status_code == 200
        assert "Response: 200 GET /items [Duration: 250.00ms]" in _messages(info_logs.records)

    @pytest.mark.anyio
    async def test_health_path_dispatch_skips_clock_and_logging(self, info_logs: pytest.LogCaptureFixture):
        """A health-check dispatch returns the downstream response untouched."""
        middleware = ApiLoggingMiddleware(app=MagicMock())
        downstream = Response(content="healthy", status_code=200)

        async def call_next(request):
            return downstream

        def exploding_time() -> float:
            raise AssertionError("clock must not be read")

        fake_time_module = SimpleNamespace(time=exploding_time)
        with patch.object(api_logging_module, "time", fake_time_module):
            response = await middleware.dispatch(self._request(method="GET", path="/health"), call_next)

        assert response is downstream
        assert info_logs.records == []

    @pytest.mark.anyio
    async def test_downstream_exception_propagates_without_response_log(self, info_logs: pytest.LogCaptureFixture):
        """If call_next raises, the request line is logged, the error propagates, no response line."""
        middleware = ApiLoggingMiddleware(app=MagicMock())

        async def call_next(request):
            raise RuntimeError("handler crashed")

        with pytest.raises(RuntimeError, match="handler crashed"):
            await middleware.dispatch(self._request(method="GET", path="/items"), call_next)

        messages = _messages(info_logs.records)
        assert messages == ["Request: GET /items"]

    @pytest.mark.anyio
    async def test_dispatch_returns_downstream_response_unchanged(self):
        """The exact downstream response object is returned to the caller."""
        middleware = ApiLoggingMiddleware(app=MagicMock())
        downstream = JSONResponse(status_code=202, content={"accepted": True})

        async def call_next(request):
            return downstream

        response = await middleware.dispatch(self._request(method="POST", path="/items"), call_next)

        assert response is downstream
        assert response.status_code == 202
