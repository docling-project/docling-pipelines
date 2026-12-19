# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Startup checks shared by the services that must never hold the Slack app-level token."""

import logging
from collections.abc import Mapping
from typing import Any

from slack_kafka_contracts import AppTokenConfiguredError, assert_no_app_token

logger = logging.getLogger(__name__)

EXIT_APP_TOKEN_CONFIGURED = 78


def guard_against_app_token(*, service: str, config: Mapping[str, Any] | None = None) -> None:
    """Exit the process with status 78 when ``config`` (default: the environment) holds an ``xapp-`` token.

    The error names the offending configuration keys and never their values. The router, answerer, and replay
    consumer call this before they read any other setting; only the bridge may hold the token.
    """
    try:
        assert_no_app_token(config)
    except AppTokenConfiguredError as error:
        logger.error("%s refuses to start: %s", service, error)
        raise SystemExit(EXIT_APP_TOKEN_CONFIGURED) from error
