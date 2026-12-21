# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""``slack-answerer`` entry point."""

import argparse
import logging
import signal
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import create_engine

from slack_answerer.adapters.dlq_publisher import QuestionDLQPublisher
from slack_answerer.adapters.flow_resolver import DocpipeApiFlowResolver
from slack_answerer.adapters.in_memory_lease import InMemoryLeaseAdapter
from slack_answerer.adapters.milvus_reader import MilvusVectorReadAdapter
from slack_answerer.adapters.postgres_lease import PostgresQuestionLeaseAdapter
from slack_answerer.adapters.slack_client import SlackThreadClient
from slack_answerer.application.answer_service import AnswerService
from slack_answerer.application.embedding_cache import EmbeddingClientCache, FlowResolver
from slack_answerer.application.prompt_builder import PromptBudgetBuilder
from slack_answerer.application.pruning import LeasePruner
from slack_answerer.domain.exceptions import AnswererError, FlowLookupError
from slack_answerer.domain.ports import LLMClientPort, QuestionLeasePort, VectorReadPort
from slack_answerer.service import SlackAnswererService
from slack_answerer.settings import VECTOR_DB_PROVIDER_MILVUS, AnswererSettings
from slack_common.health import HealthServer
from slack_common.kafka import build_consumer, build_producer, consumer_config, producer_config
from slack_common.lag import LagSampler, LagTarget, build_lag_sampler
from slack_common.logging_setup import configure_logging
from slack_common.metrics import MetricsRegistry
from slack_common.ports import ConsumerPort, ProducerPort
from slack_common.settings import EnvReader, SettingsError
from slack_common.startup import guard_against_app_token

logger = logging.getLogger(__name__)

SERVICE_NAME = "slack-answerer"
EXIT_OK = 0
EXIT_CONFIG = 78


def build_kafka_consumer(settings: AnswererSettings) -> ConsumerPort:
    """Create the manual-commit consumer in the fixed answerer group."""
    config = consumer_config(settings=settings.kafka, group_id=settings.group_id, client_id=SERVICE_NAME)
    return build_consumer(config=config)


def build_kafka_producer(settings: AnswererSettings) -> ProducerPort:
    """Create the idempotent acks=all producer for DLQ publication."""
    config = producer_config(settings=settings.kafka, client_id=SERVICE_NAME)
    return build_producer(config=config)


def build_lease_adapter_from_url(*, database_url: str) -> QuestionLeasePort:
    """Create the Postgres lease adapter when ``database_url`` is set, or the in-memory double."""
    if database_url:
        engine = create_engine(database_url)
        return PostgresQuestionLeaseAdapter(engine=engine)
    return InMemoryLeaseAdapter()


def build_lease_adapter(settings: AnswererSettings) -> QuestionLeasePort:
    """Create the Postgres lease adapter or in-memory double."""
    return build_lease_adapter_from_url(database_url=settings.database_url)


def _close_lease_adapter(leases: QuestionLeasePort) -> None:
    """Dispose the underlying database engine if ``leases`` exposes a ``close`` method."""
    close_fn = getattr(leases, "close", None)
    if callable(close_fn):
        try:
            close_fn()
        except Exception as exc:
            logger.debug("Error closing lease adapter: %s", type(exc).__name__)


def build_milvus_client(*, settings: AnswererSettings) -> Any:
    """Connect to Milvus, failing startup (naming only the error class) when it is unreachable."""
    try:
        from pymilvus import MilvusClient  # type: ignore[import-untyped]

        return MilvusClient(uri=settings.milvus_uri)
    except Exception as exc:
        msg = f"cannot connect to Milvus at MILVUS_URI ({type(exc).__name__})"
        raise SettingsError(msg) from exc


def build_vector_reader(
    *,
    settings: AnswererSettings,
    milvus_client: Any | None,
    metrics: MetricsRegistry,
) -> VectorReadPort:
    """Select the retrieval implementation for ``SLACK_VECTOR_DB_PROVIDER``; an unsupported provider fails startup."""
    if settings.vector_db_provider != VECTOR_DB_PROVIDER_MILVUS:
        msg = f"unsupported vector database provider {settings.vector_db_provider!r}"
        raise SettingsError(msg)
    client = milvus_client if milvus_client is not None else build_milvus_client(settings=settings)
    return MilvusVectorReadAdapter(client=client, metrics=metrics)


def build_flow_resolver(*, settings: AnswererSettings) -> FlowResolver:
    """Resolve the flow mapped to ``slack.ingest`` through the docpipe REST API (``DOCPIPE_API_URL``)."""
    if not settings.docpipe_api_url:
        msg = "DOCPIPE_API_URL is required to resolve the flow mapped to slack.ingest"
        raise SettingsError(msg)
    try:
        return DocpipeApiFlowResolver(base_url=settings.docpipe_api_url, token=settings.docpipe_api_token)
    except FlowLookupError as exc:
        msg = f"DOCPIPE_API_URL is invalid: {exc}"
        raise SettingsError(msg) from exc


def build_llm(*, settings: AnswererSettings) -> Any:
    """Create the configured ``LLMInferencePort`` adapter; any failure stops startup instead of faking answers."""
    try:
        from docpipe.core.adapters.llm_adapter_factory import (  # type: ignore[import-untyped]
            LLMAdapterFactory,
        )

        return LLMAdapterFactory.create_inference_adapter(
            provider=settings.llm_provider,
            model_id=settings.llm_model_id,
        )
    except Exception as exc:
        msg = f"cannot create the LLM adapter for SLACK_LLM_PROVIDER={settings.llm_provider} ({type(exc).__name__})"
        raise SettingsError(msg) from exc


def run_service(
    *,
    settings: AnswererSettings,
    consumer: ConsumerPort | None = None,
    producer: ProducerPort | None = None,
    lease_port: QuestionLeasePort | None = None,
    milvus_client: Any | None = None,
    llm: LLMClientPort | None = None,
    flow_resolver: FlowResolver | None = None,
    metrics: MetricsRegistry | None = None,
    lag_sampler: LagSampler | None = None,
) -> int:
    """Run the answerer service until SIGTERM or SIGINT.

    Raises:
        SettingsError: the bot token, vector database provider, flow lookup, Milvus or LLM configuration is unusable.
        AnswererError: the flow mapped to ``slack.ingest`` is missing or its embeddings node is unsupported.
    """
    if not settings.bot_token:
        msg = "SLACK_BOT_TOKEN is required to run slack-answerer"
        raise SettingsError(msg)

    metrics_registry = metrics or MetricsRegistry()

    # Everything that can fail on configuration is built first, so startup fails before any Kafka client exists.
    vector_reader = build_vector_reader(settings=settings, milvus_client=milvus_client, metrics=metrics_registry)
    resolver = flow_resolver or build_flow_resolver(settings=settings)
    query_embedder = EmbeddingClientCache(flow_resolver=resolver)
    active_llm: LLMClientPort = llm if llm is not None else build_llm(settings=settings)

    active_consumer = consumer or build_kafka_consumer(settings)
    active_producer = producer or build_kafka_producer(settings)
    owned_leases = lease_port is None
    active_leases = lease_port or build_lease_adapter(settings)

    slack_client = SlackThreadClient(token=settings.bot_token, metrics=metrics_registry)
    dlq_publisher = QuestionDLQPublisher(
        producer=active_producer,
        dlq_topic=settings.questions_dlq_topic,
    )

    answer_service = AnswerService(
        vector_reader=vector_reader,
        query_embedder=query_embedder,
        lease_port=active_leases,
        slack_client=slack_client,
        dlq_publisher=dlq_publisher,
        llm=active_llm,
        collection=settings.collection_name,
        holder_id=settings.holder_id,
        lease_ttl_seconds=settings.lease_ttl_seconds,
        min_score=settings.min_score,
        top_k=settings.top_k,
        max_retries=settings.max_retries,
        prompt_builder=PromptBudgetBuilder(max_prompt_tokens=settings.token_budget),
        metrics=metrics_registry,
    )

    pruner = LeasePruner(lease_port=active_leases)

    service = SlackAnswererService(
        consumer=active_consumer,
        answer_service=answer_service,
        pruner=pruner,
        metrics=metrics_registry,
        topic=settings.questions_topic,
        max_concurrency=settings.max_concurrency,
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
        # Only flag the stop here; draining and closing happen in the finally block, never inside the handler.
        logger.info("Signal received; stopping service")
        service.request_stop()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    try:
        service.start()
    finally:
        service.stop()
        try:
            active_producer.flush(5.0)
        except Exception as exc:
            logger.debug("Error flushing answerer DLQ producer: %s", type(exc).__name__)
        if owned_leases:
            _close_lease_adapter(active_leases)
        if lag_sampler is not None:
            lag_sampler.stop()
        health.stop()

    return EXIT_OK


def build_lag(*, settings: AnswererSettings, metrics: MetricsRegistry) -> LagSampler | None:
    """Create the sampler for the answerer group's lag and the depth of ``slack.questions.dlq``."""
    return build_lag_sampler(
        kafka=settings.kafka,
        targets=[LagTarget(group=settings.group_id, topic=settings.questions_topic)],
        dead_letter_topics=[settings.questions_dlq_topic],
        metrics=metrics,
        interval_seconds=settings.health.lag_sample_seconds,
        client_id=SERVICE_NAME,
    )


def release_lease(
    *,
    settings: AnswererSettings | None = None,
    team_id: str,
    channel_id: str,
    message_ts: str,
    lease_port: QuestionLeasePort | None = None,
    database_url: str = "",
) -> int:
    """Release a lease for manual DLQ replay."""
    owned = lease_port is None
    if lease_port is not None:
        leases = lease_port
    elif settings is not None:
        leases = build_lease_adapter(settings)
    else:
        leases = build_lease_adapter_from_url(database_url=database_url)
    try:
        released = leases.release(team_id=team_id, channel_id=channel_id, message_ts=message_ts)
    finally:
        if owned:
            _close_lease_adapter(leases)
    if released:
        sys.stdout.write(f"Released lease for {team_id}:{channel_id}:{message_ts}\n")
    else:
        sys.stdout.write(f"No active or completed lease found for {team_id}:{channel_id}:{message_ts}\n")
    return EXIT_OK


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None) -> int:
    """Parse CLI arguments and run the answerer service or release a lease."""
    configure_logging(service=SERVICE_NAME)
    guard_against_app_token(service=SERVICE_NAME, config=env)

    parser = argparse.ArgumentParser(prog=SERVICE_NAME, description="Slack Kafka RAG question answerer service")
    subparsers = parser.add_subparsers(dest="command")

    # Run subcommand
    subparsers.add_parser("run", help="Start the answerer consumer loop")

    # Release-lease subcommand
    release_parser = subparsers.add_parser("release-lease", help="Release an answer lease for manual DLQ replay")
    release_parser.add_argument("--team", required=True, help="Slack workspace team ID")
    release_parser.add_argument("--channel", required=True, help="Slack channel ID")
    release_parser.add_argument("--message-ts", required=True, help="Question message timestamp")

    args = parser.parse_args(list(argv) if argv is not None else sys.argv[1:])

    if args.command == "release-lease":
        try:
            reader = EnvReader(env)
            database_url = reader.secret("DATABASE_URL") or reader.secret("POSTGRES_URL")
        except SettingsError as err:
            logger.error("Configuration error: %s", err)
            return EXIT_CONFIG
        return release_lease(
            database_url=database_url,
            team_id=args.team,
            channel_id=args.channel,
            message_ts=args.message_ts,
        )

    try:
        settings = AnswererSettings.from_environment(env=env)
    except SettingsError as err:
        logger.error("Configuration error: %s", err)
        return EXIT_CONFIG

    metrics = MetricsRegistry()
    try:
        return run_service(
            settings=settings,
            metrics=metrics,
            lag_sampler=build_lag(settings=settings, metrics=metrics),
        )
    except (SettingsError, AnswererError) as err:
        logger.error("Startup failed: %s", err)
        return EXIT_CONFIG


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
