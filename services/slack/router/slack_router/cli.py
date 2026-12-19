# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""``slack-router`` entry point."""

import argparse
import logging
import signal
import sys
from collections.abc import Callable, Mapping, Sequence

from slack_common.clock import ClockPort, SystemClock
from slack_common.health import HealthServer
from slack_common.kafka import build_consumer, build_producer, consumer_config, producer_config
from slack_common.lag import LagSampler, LagTarget, build_lag_sampler
from slack_common.logging_setup import configure_logging
from slack_common.metrics import MetricsRegistry
from slack_common.ports import ConsumerPort, ProducerPort
from slack_common.registry import RegistryJsonSerializer, ValueSerializer
from slack_common.settings import SettingsError
from slack_common.startup import guard_against_app_token
from slack_router.channel_type import ChannelTypeResolver
from slack_router.service import RouterService, fetch_bot_identity
from slack_router.settings import RouterSettings
from slack_router.slack_api import SlackApiPort, build_web_client

logger = logging.getLogger(__name__)

SERVICE_NAME = "slack-router"
EXIT_CONFIG = 78

SlackFactory = Callable[[RouterSettings], SlackApiPort]
ConsumerFactory = Callable[[RouterSettings], ConsumerPort]
ProducerFactory = Callable[[RouterSettings], ProducerPort]
SerializerFactory = Callable[[RouterSettings], ValueSerializer]
LagSamplerFactory = Callable[..., LagSampler | None]


def build_slack(settings: RouterSettings) -> SlackApiPort:
    """Create the Web API client for the bot token."""
    return build_web_client(token=settings.bot_token)


def build_kafka_consumer(settings: RouterSettings) -> ConsumerPort:
    """Create the manual-commit consumer in the fixed router group."""
    config = consumer_config(settings=settings.kafka, group_id=settings.group_id, client_id=SERVICE_NAME)
    return build_consumer(config=config)


def build_kafka_producer(settings: RouterSettings) -> ProducerPort:
    """Create the idempotent ``acks=all`` producer."""
    config = producer_config(settings=settings.kafka, client_id=SERVICE_NAME)
    return build_producer(config=config)


def build_serializer(settings: RouterSettings) -> ValueSerializer:
    """Create the Schema Registry serializer for the input and question topics."""
    return RegistryJsonSerializer(
        settings=settings.schema_registry, topics=[settings.input_topic, settings.questions_topic]
    )


def build_lag(*, settings: RouterSettings, metrics: MetricsRegistry) -> LagSampler | None:
    """Create the sampler that reports the router group's lag on ``slack.raw`` (None when turned off)."""
    return build_lag_sampler(
        kafka=settings.kafka,
        targets=[LagTarget(group=settings.group_id, topic=settings.raw_topic)],
        dead_letter_topics=[],
        metrics=metrics,
        interval_seconds=settings.health.lag_sample_seconds,
        client_id=SERVICE_NAME,
    )


def parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line (``--ingest-only`` replays raw records without emitting questions)."""
    parser = argparse.ArgumentParser(
        prog=SERVICE_NAME, description="Route slack.raw records to ingest and question events."
    )
    parser.add_argument(
        "--ingest-only",
        action="store_true",
        help="emit ingest events only and never question events (replay of old records)",
    )
    return parser.parse_args(argv)


def build_service(
    *,
    settings: RouterSettings,
    consumer: ConsumerPort,
    producer: ProducerPort,
    serializer: ValueSerializer,
    slack: SlackApiPort,
    clock: ClockPort,
    metrics: MetricsRegistry,
) -> RouterService:
    """Wire the resolver and the bot identity (``auth.test``) into the service."""
    return RouterService(
        settings=settings,
        consumer=consumer,
        producer=producer,
        serializer=serializer,
        resolver=ChannelTypeResolver(slack=slack, metrics=metrics, cache_size=settings.channel_cache_size),
        bot=fetch_bot_identity(slack=slack),
        clock=clock,
        metrics=metrics,
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    slack_factory: SlackFactory = build_slack,
    consumer_factory: ConsumerFactory = build_kafka_consumer,
    producer_factory: ProducerFactory = build_kafka_producer,
    serializer_factory: SerializerFactory = build_serializer,
    lag_sampler_factory: LagSamplerFactory = build_lag,
    install_signals: bool = True,
) -> int:
    """Run the router until SIGTERM or SIGINT; return the process exit status."""
    guard_against_app_token(service=SERVICE_NAME, config=env)
    arguments = parse_arguments(argv)
    try:
        settings = RouterSettings.from_environment(env=env, ingest_only=arguments.ingest_only)
    except SettingsError as error:
        configure_logging(service=SERVICE_NAME)
        logger.error("invalid configuration: %s", error)
        return EXIT_CONFIG
    configure_logging(service=SERVICE_NAME, level=settings.log_level)
    metrics = MetricsRegistry()
    service = build_service(
        settings=settings,
        consumer=consumer_factory(settings),
        producer=producer_factory(settings),
        serializer=serializer_factory(settings),
        slack=slack_factory(settings),
        clock=SystemClock(),
        metrics=metrics,
    )
    health = HealthServer(
        host=settings.health.host, port=settings.health.port, liveness=service.liveness, metrics=metrics
    )
    health.start()
    sampler = lag_sampler_factory(settings=settings, metrics=metrics)
    if sampler is not None:
        sampler.start()
    if install_signals:
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: service.request_stop())
    logger.info(
        "router started input_topic=%s group=%s ingest_only=%s",
        settings.input_topic,
        settings.group_id,
        settings.ingest_only,
    )
    try:
        return service.run()
    finally:
        if sampler is not None:
            sampler.stop()
        health.stop()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
