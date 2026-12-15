# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Standalone event ingest worker entrypoint."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import threading
from types import FrameType

from docpipe.core.constants.constants import EnvironmentVariables
from docpipe.core.event_streaming.factory import EventStreamingFactory
from docpipe.utils.infrastructure.logging import (
    configure_third_party_loggers,
    get_logger,
    set_dpk_log_level_from_ds_log_level,
    setup_logging,
)

logger = get_logger(__name__)


def _initialize_worker_services() -> None:
    """Initialize storage, secret providers, audit logger, and custom operators."""
    from docpipe.core.job_management.adapters.config.job_management_factory import get_default_factory
    from docpipe.integrations.secrets.vault_initializer import initialize_secret_providers
    from docpipe.utils.infrastructure.audit import initialize_audit_logger
    from docpipe.utils.infrastructure.filesystem import get_data_path

    try:
        get_default_factory().initialize_storage()
    except Exception as exc:
        msg = f"STARTUP ERROR — storage initialization failed: {exc}"
        print(msg, file=sys.stderr, flush=True)
        logger.error("Storage initialization failed during startup: %s", exc)
        raise

    initialize_secret_providers()
    initialize_audit_logger()

    custom_operators_dir = get_data_path(sub_dir="/custom_operators")
    existing_custom_ops = os.getenv(EnvironmentVariables.DOCPIPE_CUSTOM_OPERATORS, "")
    custom_op_paths = [p for p in existing_custom_ops.split(",") if p.strip()]
    if custom_operators_dir not in custom_op_paths:
        custom_op_paths.append(custom_operators_dir)
        os.environ[EnvironmentVariables.DOCPIPE_CUSTOM_OPERATORS] = ",".join(custom_op_paths)


def main() -> int:
    """Run the standalone Kafka event ingest worker."""
    set_dpk_log_level_from_ds_log_level()
    setup_logging()
    log_level_name = os.getenv(EnvironmentVariables.DS_LOG_LEVEL, "INFO").upper()
    log_level = logging.getLevelName(log_level_name)
    _handler = logging.StreamHandler(sys.stdout)
    configure_third_party_loggers(log_level=log_level, handler=_handler)

    logger.info("Starting standalone docling-pipelines event ingest worker...")

    try:
        _initialize_worker_services()
    except Exception:
        logger.exception("Worker service initialization failed")
        return 1

    listener = EventStreamingFactory.create_kafka_listener()
    if listener is None:
        logger.error(
            "Event streaming is disabled (%s!=true). Set %s=true and required Kafka settings to run the worker.",
            EnvironmentVariables.DOCPIPE_EVENT_STREAMING_ENABLED,
            EnvironmentVariables.DOCPIPE_EVENT_STREAMING_ENABLED,
        )
        return 1

    shutdown_event = threading.Event()
    shutdown_signal: list[int] = []

    def _signal_handler(signum: int, frame: FrameType | None) -> None:
        shutdown_signal.append(signum)
        shutdown_event.set()

    signal.signal(signal.SIGTERM, _signal_handler)
    signal.signal(signal.SIGINT, _signal_handler)

    listener.start()
    logger.info("Event ingest worker listener started.")

    try:
        while not shutdown_event.is_set():
            if shutdown_event.wait(timeout=0.5):
                break
            if not listener.is_alive() or listener.is_failed():
                logger.error("Kafka event listener died or entered failed state. Exiting with error.")
                return 1
        if shutdown_signal:
            signame = signal.Signals(shutdown_signal[0]).name
            logger.info("Received %s signal. Initiating graceful shutdown...", signame)
    finally:
        logger.info("Stopping Kafka event listener...")
        asyncio.run(listener.stop())
        logger.info("Kafka event listener stopped.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
