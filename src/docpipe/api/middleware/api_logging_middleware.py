# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""API logging middleware for HTTP requests and responses."""

import logging
import time
from typing import ClassVar

from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)


class ApiLoggingMiddleware(BaseHTTPMiddleware):
    """Middleware to log HTTP requests and responses with transaction ID and timing."""

    # Health check endpoints to filter out from logging
    HEALTH_CHECK_PATHS: ClassVar[set[str]] = {
        "/health",
        "/",
        "/v2/retrieval/healthz",
        "/v2/retrieval/readyz",
    }

    async def dispatch(self, request, call_next):
        """Log request and response with timing information."""
        # Skip logging for health check endpoints
        if request.url.path in self.HEALTH_CHECK_PATHS:
            return await call_next(request)

        # Log incoming request
        start_time = time.time()
        logger.info("Request: %s %s", request.method, request.url.path)

        # Process request
        response = await call_next(request)

        # Calculate request duration
        duration_ms = (time.time() - start_time) * 1000

        # Log response
        logger.info(
            "Response: %s %s %s [Duration: %.2fms]",
            response.status_code,
            request.method,
            request.url.path,
            duration_ms,
        )

        return response
