# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Factories for event streaming services and adapters."""

import os
from pathlib import Path

from docpipe.core.assets.common.factories.asset_repository_factory import AssetRepositoryFactory
from docpipe.core.assets.flows.application.services import FlowService
from docpipe.core.assets.flows.domain.models.flow import Flow
from docpipe.core.constants import DocpipeConfigKeys, EnvironmentVariables
from docpipe.core.event_streaming.dispatch_service import EventDispatchService
from docpipe.core.event_streaming.kafka_listener import KafkaEventListener
from docpipe.core.event_streaming.mapping_service import EventMappingService
from docpipe.core.orchestration.streaming.streaming_orchestrator import StreamingOrchestrator
from docpipe.storage.factory import StorageFactory
from docpipe.utils.infrastructure.config_utils import DEFAULT_STORAGE_BACKEND, DocpipeConfigLoader
from docpipe.utils.infrastructure.filesystem import get_data_path
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger(__name__)


class EventStreamingFactory:
    """Create event streaming services using the configured storage backend."""

    @staticmethod
    def create_event_dispatch_service() -> EventDispatchService:
        """Create the dispatcher with mapping storage, saved flows, and streaming execution."""
        return EventDispatchService(
            mapping_service=EventStreamingFactory.create_event_mapping_service(),
            flow_service=FlowService(repository=AssetRepositoryFactory.create_repository(asset_type=Flow)),
            orchestrator=StreamingOrchestrator(),
        )

    @staticmethod
    def create_kafka_listener() -> KafkaEventListener | None:
        """Create a Kafka listener only when explicitly enabled by the environment."""
        enabled = os.getenv(EnvironmentVariables.DOCPIPE_EVENT_STREAMING_ENABLED, "false").strip().lower()
        if enabled == "true":
            return KafkaEventListener.from_environment(
                dispatch_service=EventStreamingFactory.create_event_dispatch_service(),
            )
        return None

    @staticmethod
    def create_event_mapping_service() -> EventMappingService:
        """Build the mapping service from ``DocpipeConfigLoader`` storage settings with filesystem defaults."""
        storage_backend, storage_config = DocpipeConfigLoader.get_storage(
            key="event_mappings", default_type=DEFAULT_STORAGE_BACKEND
        )
        storage_backend = storage_backend.lower()
        if storage_backend == "filesystem":
            storage_config = {"base_dir": storage_config.get(DocpipeConfigKeys.BASE_DIR) or get_data_path()}
        elif storage_backend == "duckdb":
            database_path = storage_config.get("database_path") or str(Path(get_data_path()) / "event_mappings.duckdb")
            storage_config = {"database_path": database_path}
        elif storage_backend == "postgres":
            if "postgres" in storage_config and isinstance(storage_config["postgres"], dict):
                schema = storage_config.get("schema")
                postgres_cfg = storage_config.get("postgres")
            else:
                schema = storage_config.get("schema")
                postgres_cfg = {k: v for k, v in storage_config.items() if k != "schema"}
            storage_config = {"postgres": postgres_cfg}
            if schema is not None:
                storage_config["schema"] = schema

        storage = StorageFactory.create_key_value_storage(storage_type=storage_backend, **storage_config)
        return EventMappingService(storage=storage)
