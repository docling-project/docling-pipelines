# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Recognise a Slack rate-limit response without depending on one client library's exception type."""

from typing import Any

from slack_common.metric_names import METRIC_SLACK_429
from slack_common.metrics import MetricsRegistry

HTTP_TOO_MANY_REQUESTS = 429


def is_rate_limited(error: BaseException) -> bool:
    """Return True when ``error`` carries an HTTP 429 response (``slack_sdk.errors.SlackApiError`` shape)."""
    response: Any = getattr(error, "response", None)
    return getattr(response, "status_code", None) == HTTP_TOO_MANY_REQUESTS


def count_rate_limit(*, metrics: MetricsRegistry, component: str) -> None:
    """Count one HTTP 429 from the Slack Web API for ``component``."""
    metrics.inc(METRIC_SLACK_429, labels={"component": component})
