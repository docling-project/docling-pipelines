# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Shared process startup helpers used by both the REST API and standalone workers."""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable
from typing import Any

from docpipe.core.constants.constants import EnvironmentVariables
from docpipe.core.job_management.adapters.config.job_management_factory import get_default_factory
from docpipe.utils.infrastructure.logging import (
    configure_third_party_loggers,
    get_logger,
    set_dpk_log_level_from_ds_log_level,
    setup_logging,
)

logger = get_logger(__name__)


def resolve_log_level(*, raw_level: str | None = None) -> int:
    """Resolve a logging level name to an integer level, defaulting to ``logging.INFO``.

    Args:
        raw_level: Explicit level string; reads ``DS_LOG_LEVEL`` when omitted.

    Returns:
        Numeric ``logging`` level constant (falls back to ``logging.INFO`` on unknown values).
    """
    level_name = (raw_level if raw_level is not None else os.getenv(EnvironmentVariables.DS_LOG_LEVEL, "INFO")).strip()
    resolved = logging.getLevelNamesMapping().get(level_name.upper())
    if isinstance(resolved, int):
        return resolved
    return logging.INFO


def configure_process_logging() -> None:
    """Initialize docpipe and third-party logging consistently for API and worker processes."""
    set_dpk_log_level_from_ds_log_level()
    setup_logging()
    log_level = resolve_log_level()
    handler = logging.StreamHandler(sys.stdout)
    configure_third_party_loggers(log_level=log_level, handler=handler)


def initialize_platform_services(*, storage_factory_getter: Callable[[], Any] | None = None) -> None:
    """Initialize storage, secret providers, and audit handlers, failing startup on a storage error.

    Args:
        storage_factory_getter: Optional callable returning the job-management factory;
            defaults to ``get_default_factory``.

    Raises:
        Exception: Re-raises any exception from ``initialize_storage()``.
    """
    factory_getter = storage_factory_getter or get_default_factory
    try:
        factory_getter().initialize_storage()
    except Exception as exc:
        msg = f"STARTUP ERROR - storage initialization failed: {exc}"
        print(msg, file=sys.stderr, flush=True)
        logger.error("Storage initialization failed during startup: %s", exc)
        raise

    # Register secret providers (no-op when secrets.vault.enabled=false in config)
    from docpipe.integrations.secrets.vault_initializer import initialize_secret_providers

    initialize_secret_providers()

    # Build the audit handlers now so a bad audit.file shows up at start-up (fail-open: stdout stays active)
    from docpipe.utils.infrastructure.audit import initialize_audit_logger

    initialize_audit_logger()


def register_custom_operators_path() -> None:
    """Add the custom operators catalog to ``DOCPIPE_CUSTOM_OPERATORS`` for runtime discovery."""
    from docpipe.utils.infrastructure.filesystem import get_data_path

    custom_operators_dir = get_data_path(sub_dir="/custom_operators")
    existing_custom_ops = os.getenv(EnvironmentVariables.DOCPIPE_CUSTOM_OPERATORS, "")
    custom_op_paths = [p for p in existing_custom_ops.split(",") if p.strip()]
    if custom_operators_dir not in custom_op_paths:
        custom_op_paths.append(custom_operators_dir)
        os.environ[EnvironmentVariables.DOCPIPE_CUSTOM_OPERATORS] = ",".join(custom_op_paths)
