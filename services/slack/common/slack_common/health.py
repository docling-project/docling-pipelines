# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A tiny HTTP server for ``/healthz`` (liveness) and ``/metrics`` (Prometheus text)."""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from slack_common.metrics import MetricsRegistry

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HealthStatus:
    """The liveness verdict of a service and, when unhealthy, a short reason without secrets or content."""

    healthy: bool
    reason: str = "ok"


LivenessCheck = Callable[[], HealthStatus]


class HealthServer:
    """Serve ``/healthz`` (200 healthy, 503 unhealthy) and ``/metrics`` on a background thread."""

    def __init__(self, *, host: str, port: int, liveness: LivenessCheck, metrics: MetricsRegistry) -> None:
        self._liveness = liveness
        self._metrics = metrics
        self._server = ThreadingHTTPServer((host, port), self._handler_class())
        self._thread = threading.Thread(target=self._server.serve_forever, name="slack-health", daemon=True)

    @property
    def port(self) -> int:
        """Return the bound port (useful when started with port 0)."""
        return int(self._server.server_address[1])

    def start(self) -> None:
        """Start serving on a daemon thread."""
        self._thread.start()

    def stop(self) -> None:
        """Stop serving and release the socket."""
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    def _handler_class(self) -> type[BaseHTTPRequestHandler]:
        """Return a request handler class bound to this server's liveness check and metrics."""
        liveness = self._liveness
        metrics = self._metrics

        class Handler(BaseHTTPRequestHandler):
            """Answer ``GET /healthz`` and ``GET /metrics``; every other path is 404."""

            def do_GET(self) -> None:
                """Dispatch a GET request."""
                if self.path == "/healthz":
                    status = liveness()
                    self._reply(code=200 if status.healthy else 503, body=status.reason)
                elif self.path == "/metrics":
                    self._reply(code=200, body=metrics.render(), content_type="text/plain; version=0.0.4")
                else:
                    self._reply(code=404, body="not found")

            def log_message(self, format: str, *args: Any) -> None:
                """Send access logs to the debug log instead of stderr."""
                logger.debug("health request %s", format % args)

            def _reply(self, *, code: int, body: str, content_type: str = "text/plain") -> None:
                """Write one complete text response."""
                payload = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        return Handler
