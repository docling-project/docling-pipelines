# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Standalone event ingest worker entrypoint."""

from __future__ import annotations

import signal
import sys
import threading
from types import FrameType

from docpipe.core.bootstrap import (
    configure_process_logging,
    initialize_platform_services,
    register_custom_operators_path,
)
from docpipe.core.constants.constants import EnvironmentVariables
from docpipe.core.event_streaming.factory import EventStreamingFactory
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger(__name__)


def _initialize_worker_services() -> None:
    """Initialize storage, secret providers, audit logger, and custom operators via shared helpers."""
    initialize_platform_services()
    register_custom_operators_path()


def main() -> int:
    """Run the standalone Kafka event ingest worker until signalled or the listener fails.

    Returns:
        ``0`` when terminated cleanly by ``SIGTERM`` or ``SIGINT`` after draining any active
        event, or ``1`` if service initialization fails, event streaming is disabled, or the
        listener thread stops or enters a failed state unexpectedly.
    """
    configure_process_logging()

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
        listener.stop_sync()
        logger.info("Kafka event listener stopped.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
