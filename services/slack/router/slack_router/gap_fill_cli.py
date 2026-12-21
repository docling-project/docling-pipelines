# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""``slack-gap-fill`` entry point: re-emit ``create`` events for a window of channel history after an outage."""

import argparse
import logging
import math
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime

from slack_common.clock import ClockPort, SystemClock
from slack_common.logging_setup import configure_logging
from slack_common.metrics import MetricsRegistry
from slack_common.ports import ProducerPort
from slack_common.registry import ValueSerializer
from slack_common.settings import EnvReader, SettingsError
from slack_common.startup import guard_against_app_token
from slack_router.channel_type import ChannelTypeResolver
from slack_router.cli import build_kafka_producer, build_serializer, build_slack
from slack_router.gap_fill import GapFillError, GapFillJob, GapFillSettings
from slack_router.service import fetch_bot_identity
from slack_router.settings import RouterSettings
from slack_router.slack_api import SlackApiPort

logger = logging.getLogger(__name__)

SERVICE_NAME = "slack-gap-fill"
EXIT_CONFIG = 78
EXIT_FAILED = 1


def parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(
        prog=SERVICE_NAME, description="Emit create ingest events for the messages of a window of channel history."
    )
    parser.add_argument(
        "--channel", action="append", default=[], help="channel id (repeat, or SLACK_GAP_FILL_CHANNELS)"
    )
    parser.add_argument("--oldest", required=True, help="start of the window: ISO 8601 UTC time or a Slack timestamp")
    parser.add_argument("--latest", default="", help="end of the window (default: now)")
    parser.add_argument("--requests-per-second", type=float, default=None, help="Slack history requests per second")
    parser.add_argument("--events-per-second", type=float, default=None, help="events produced per second")
    parser.add_argument("--page-size", type=int, default=None, help="messages per history request")
    return parser.parse_args(argv)


def slack_timestamp(*, value: str, now: datetime) -> str:
    """Return ``value`` (ISO 8601 UTC or a Slack timestamp) as a Slack timestamp; empty means ``now``."""
    text = value.strip()
    if not text:
        return f"{now.timestamp():.6f}"
    try:
        float(text)
    except ValueError:
        pass
    else:
        return text
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        msg = "a window bound must be an ISO 8601 time or a Slack timestamp"
        raise SettingsError(msg) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return f"{parsed.timestamp():.6f}"


def build_gap_fill_settings(
    *, arguments: argparse.Namespace, router: RouterSettings, env: Mapping[str, str] | None, now: datetime
) -> GapFillSettings:
    """Combine the command line, the environment, and the router settings into the job settings."""
    reader = EnvReader(env)
    channels = list(arguments.channel) or reader.get("SLACK_GAP_FILL_CHANNELS").split(",")
    channels = [channel.strip() for channel in channels if channel.strip()]
    if not channels:
        msg = "at least one --channel (or SLACK_GAP_FILL_CHANNELS) is required"
        raise SettingsError(msg)
    requests = (
        arguments.requests_per_second
        if arguments.requests_per_second is not None
        else reader.number("SLACK_GAP_FILL_REQUESTS_PER_SECOND", default=0.5)
    )
    events = (
        arguments.events_per_second
        if arguments.events_per_second is not None
        else reader.number("SLACK_GAP_FILL_EVENTS_PER_SECOND", default=50.0)
    )
    page = (
        arguments.page_size
        if arguments.page_size is not None
        else reader.integer("SLACK_GAP_FILL_PAGE_SIZE", default=200, maximum=999)
    )
    if not math.isfinite(requests) or not math.isfinite(events) or requests <= 0 or events <= 0 or page <= 0:
        msg = "rates and the page size must be finite and positive"
        raise SettingsError(msg)
    if page > 999:
        msg = "page size must be at most 999"
        raise SettingsError(msg)
    return GapFillSettings(
        channels=tuple(channels),
        oldest=slack_timestamp(value=arguments.oldest, now=now),
        latest=slack_timestamp(value=arguments.latest, now=now),
        input_topic=router.input_topic,
        requests_per_second=requests,
        events_per_second=events,
        page_size=page,
        delivery_timeout_seconds=router.delivery_timeout_seconds,
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    slack_factory: Callable[[RouterSettings], SlackApiPort] = build_slack,
    producer_factory: Callable[[RouterSettings], ProducerPort] = build_kafka_producer,
    serializer_factory: Callable[[RouterSettings], ValueSerializer] = build_serializer,
    clock: ClockPort | None = None,
) -> int:
    """Run one gap fill and return the process exit status (0 on success)."""
    configure_logging(service=SERVICE_NAME)
    guard_against_app_token(service=SERVICE_NAME, config=env)
    arguments = parse_arguments(argv)
    clock = clock or SystemClock()
    try:
        router = RouterSettings.from_environment(env=env)
        settings = build_gap_fill_settings(arguments=arguments, router=router, env=env, now=clock.now())
    except SettingsError as error:
        logger.error("invalid configuration: %s", error)
        return EXIT_CONFIG
    configure_logging(service=SERVICE_NAME, level=router.log_level)
    metrics = MetricsRegistry()
    slack = slack_factory(router)
    producer = producer_factory(router)
    job = GapFillJob(
        settings=settings,
        slack=slack,
        producer=producer,
        serializer=serializer_factory(router),
        resolver=ChannelTypeResolver(slack=slack, metrics=metrics, cache_size=router.channel_cache_size),
        bot=fetch_bot_identity(slack=slack),
        clock=clock,
        metrics=metrics,
    )
    try:
        report = job.run()
    except GapFillError as error:
        logger.error("%s", error)
        return EXIT_FAILED
    finally:
        producer.flush(router.delivery_timeout_seconds)
    logger.info(
        "gap fill finished channels=%s messages=%s events=%s requests=%s rate_limited=%s skipped=%s",
        report.channels,
        report.messages_seen,
        report.events_produced,
        report.requests,
        report.rate_limited,
        report.skipped,
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
