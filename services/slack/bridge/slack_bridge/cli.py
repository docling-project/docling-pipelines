# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""``slack-bridge`` entry point."""

import logging
import signal
import sys
from collections.abc import Callable, Mapping, Sequence

from slack_bridge.relay import EnvelopeRelay
from slack_bridge.service import BridgeService
from slack_bridge.settings import BridgeSettings
from slack_bridge.socket_client import SlackSdkSocket, SocketPort
from slack_bridge.state import BridgeState
from slack_common.clock import ClockPort, SystemClock
from slack_common.health import HealthServer
from slack_common.kafka import build_producer, producer_config
from slack_common.logging_setup import configure_logging
from slack_common.metrics import MetricsRegistry
from slack_common.ports import ProducerPort
from slack_common.settings import SettingsError

logger = logging.getLogger(__name__)

SERVICE_NAME = "slack-bridge"
EXIT_CONFIG = 78

SocketFactory = Callable[[BridgeSettings], SocketPort]
ProducerFactory = Callable[[BridgeSettings], ProducerPort]


def build_socket(settings: BridgeSettings) -> SocketPort:
    """Create the real Socket Mode connection (nothing is opened until ``connect``)."""
    from slack_sdk.socket_mode import SocketModeClient

    return SlackSdkSocket(client=SocketModeClient(app_token=settings.app_token, auto_reconnect_enabled=True))


def build_kafka_producer(settings: BridgeSettings) -> ProducerPort:
    """Create the idempotent ``acks=all`` producer bounded to the acknowledgement window."""
    config = producer_config(settings=settings.kafka, overrides=settings.producer_overrides(), client_id=SERVICE_NAME)
    return build_producer(config=config)


def build_service(
    *,
    settings: BridgeSettings,
    producer: ProducerPort,
    socket: SocketPort,
    clock: ClockPort,
    metrics: MetricsRegistry,
) -> BridgeService:
    """Wire the relay, the liveness state, and the service together."""
    state = BridgeState(
        connection_lost_seconds=settings.connection_lost_seconds,
        delivery_failure_seconds=settings.delivery_failure_seconds,
        started_at=clock.monotonic(),
    )
    relay = EnvelopeRelay(
        producer=producer,
        topic=settings.raw_topic,
        ack=socket.acknowledge,
        clock=clock,
        metrics=metrics,
        state=state,
    )
    return BridgeService(
        producer=producer,
        socket=socket,
        relay=relay,
        state=state,
        clock=clock,
        metrics=metrics,
        flush_seconds=settings.shutdown_flush_seconds,
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    socket_factory: SocketFactory = build_socket,
    producer_factory: ProducerFactory = build_kafka_producer,
    install_signals: bool = True,
) -> int:
    """Run the bridge until SIGTERM or SIGINT; return the process exit status."""
    del argv
    try:
        settings = BridgeSettings.from_environment(env=env)
    except SettingsError as error:
        configure_logging(service=SERVICE_NAME)
        logger.error("invalid configuration: %s", error)
        return EXIT_CONFIG
    configure_logging(service=SERVICE_NAME, level=settings.log_level)
    metrics = MetricsRegistry()
    clock = SystemClock()
    service = build_service(
        settings=settings,
        producer=producer_factory(settings),
        socket=socket_factory(settings),
        clock=clock,
        metrics=metrics,
    )
    health = HealthServer(
        host=settings.health.host, port=settings.health.port, liveness=service.liveness, metrics=metrics
    )
    health.start()
    if install_signals:
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: service.request_stop())
    logger.info("bridge started topic=%s", settings.raw_topic)
    try:
        return service.run()
    finally:
        health.stop()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
