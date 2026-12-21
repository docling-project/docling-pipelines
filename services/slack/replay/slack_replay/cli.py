# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""``slack-replay-consumer`` entry point."""

import argparse
import logging
import signal
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from slack_common.clock import SystemClock
from slack_common.health import HealthServer
from slack_common.kafka import build_consumer, build_producer, consumer_config, producer_config
from slack_common.lag import LagSampler, LagTarget, build_lag_sampler
from slack_common.logging_setup import configure_logging
from slack_common.metrics import MetricsRegistry
from slack_common.ports import ConsumerPort, ProducerPort
from slack_common.settings import SettingsError
from slack_common.startup import guard_against_app_token
from slack_replay.application.replay_service import IngestDLQReplayService
from slack_replay.application.supersession_scanner import SupersessionScanner
from slack_replay.service import SlackReplayConsumerService
from slack_replay.settings import ReplaySettings

logger = logging.getLogger(__name__)

SERVICE_NAME = "slack-replay-consumer"
EXIT_OK = 0
EXIT_CONFIG = 78


def build_kafka_consumer(settings: ReplaySettings) -> ConsumerPort:
    """Create the manual-commit consumer in the fixed replay group."""
    config = consumer_config(settings=settings.kafka, group_id=settings.group_id, client_id=SERVICE_NAME)
    return build_consumer(config=config)


def build_kafka_producer(settings: ReplaySettings) -> ProducerPort:
    """Create the idempotent acks=all producer."""
    config = producer_config(settings=settings.kafka, client_id=SERVICE_NAME)
    return build_producer(config=config)


def build_scan_consumer(settings: ReplaySettings) -> ConsumerPort:
    """Create a consumer for reading specific partitions during supersession scanning."""
    config = {
        "bootstrap.servers": settings.kafka.bootstrap_servers,
        "group.id": settings.group_id,
        "enable.auto.commit": False,
        "enable.auto.offset.store": False,
        "client.id": f"{SERVICE_NAME}-scanner",
    }
    config.update(settings.kafka.security_config())
    return build_consumer(config=config)


def run_service(
    *,
    settings: ReplaySettings,
    consumer: ConsumerPort | None = None,
    producer: ProducerPort | None = None,
    scan_consumer: ConsumerPort | None = None,
    metrics: MetricsRegistry | None = None,
    lag_sampler: LagSampler | None = None,
) -> int:
    """Run the replay consumer service until SIGTERM or SIGINT."""
    metrics_registry = metrics or MetricsRegistry()
    active_consumer = consumer or build_kafka_consumer(settings)
    active_producer = producer or build_kafka_producer(settings)
    active_scanner_consumer = scan_consumer or build_scan_consumer(settings)

    scanner = SupersessionScanner(scan_consumer=active_scanner_consumer)
    replay_service = IngestDLQReplayService(
        producer=active_producer,
        scanner=scanner,
        metrics=metrics_registry,
        clock=SystemClock(),
        input_topic=settings.input_topic,
        max_replays=settings.max_replays,
        rate_per_second=settings.rate_per_second,
    )

    service = SlackReplayConsumerService(
        consumer=active_consumer,
        replay_service=replay_service,
        dlq_topic=settings.dlq_topic,
    )

    health = HealthServer(
        host=settings.health.host,
        port=settings.health.port,
        liveness=service,
        metrics=metrics_registry,
    )
    health.start()
    if lag_sampler is not None:
        lag_sampler.start()

    def handle_signal(_sig: int, _frame: Any) -> None:
        # Only flag the stop here; closing the consumer and the health server happens in the finally block.
        logger.info("Signal received; stopping replay consumer")
        service.request_stop()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    try:
        service.start()
    finally:
        service.stop()
        scanner.close()
        try:
            active_producer.flush(5.0)
        except Exception as exc:
            logger.debug("Error flushing replay producer: %s", type(exc).__name__)
        if lag_sampler is not None:
            lag_sampler.stop()
        health.stop()

    return EXIT_OK


def build_lag(*, settings: ReplaySettings, metrics: MetricsRegistry) -> LagSampler | None:
    """Create the sampler for the replay group's lag and the dead-letter depth of the ingest dead-letter topic."""
    return build_lag_sampler(
        kafka=settings.kafka,
        targets=[LagTarget(group=settings.group_id, topic=settings.dlq_topic)],
        dead_letter_topics=[settings.dlq_topic],
        metrics=metrics,
        interval_seconds=settings.health.lag_sample_seconds,
        client_id=SERVICE_NAME,
    )


def parse_arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(prog=SERVICE_NAME, description="Slack Kafka RAG dead-letter replay consumer")
    return parser.parse_args(list(argv) if argv is not None else sys.argv[1:])


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None) -> int:
    """Parse CLI arguments and run the replay consumer service."""
    configure_logging(service=SERVICE_NAME)
    guard_against_app_token(service=SERVICE_NAME, config=env)

    parse_arguments(argv)

    try:
        settings = ReplaySettings.from_environment(env=env)
    except SettingsError as err:
        logger.error("Configuration error: %s", err)
        return EXIT_CONFIG

    metrics = MetricsRegistry()
    return run_service(settings=settings, metrics=metrics, lag_sampler=build_lag(settings=settings, metrics=metrics))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
